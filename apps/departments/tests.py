from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.organisations.models import Campus, School
from apps.students.models import Student

from .models import Appointment, Book, Item, Leave, Loan, Movement, Route, StaffRecord, Trip, Vehicle
from .registers import REGISTERS


class DepartmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = School.objects.create(name="Academy", code="AC")
        cls.other = School.objects.create(name="Elsewhere", code="OT")
        cls.today = timezone.localdate()
        cls.people = {
            role: User.objects.create_user(role, role=role, school=cls.school)
            for role in {spec.role for spec in REGISTERS.values()} | {"teacher", "admin"}
        }
        cls.students = []
        for school in [cls.school, cls.other]:
            campus = Campus.objects.create(name="Main", code="M", school=school)
            for name in ["One", "Two"]:
                cls.students.append(Student.objects.create(
                    school=school, campus=campus, first_name=name, last_name="Learner", gender="female",
                    admission_number=f"{school.code}-{name}", admission_date=cls.today,
                    date_of_birth=cls.today - timedelta(days=4000),
                ))

    def create(self, key, expected=302, **data):
        response = self.client.post(reverse("departments:create", args=[key]), data)
        self.assertEqual(response.status_code, expected, response.context["form"].errors if response.status_code == 200 else "")
        if expected == 200:
            self.assertTrue(response.context["form"].errors)

    def act(self, key, obj, action, expected=302):
        response = self.client.post(reverse("departments:transition", args=[key, obj.pk]), {"action": action})
        self.assertEqual(response.status_code, expected)
        obj.refresh_from_db()

    def test_every_register_and_dashboard_link(self):
        for key, spec in REGISTERS.items():
            with self.subTest(key=key):
                self.client.force_login(self.people[spec.role])
                url = reverse("departments:register", args=[key])
                self.assertContains(self.client.get("/"), url)
                self.assertContains(self.client.get(url), spec.create_label)
                self.assertContains(self.client.get(reverse("departments:create", args=[key])), "Save record")
                self.client.force_login(self.people["teacher"])
                self.assertNotContains(self.client.get("/"), url)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(reverse("departments:create", args=[key]), {}).status_code, 403)

    def test_staff_contract_review_and_account_separation(self):
        self.client.force_login(self.people["hr_officer"])
        data = dict(employee=self.people["teacher"].pk, staff_number="T-01", job_title="Tutor",
                    department="Languages", joined_on=self.today, status="onboarding")
        self.create("staff", expected=200, contract_end=self.today - timedelta(days=1), **data)
        self.create("staff", contract_end=self.today + timedelta(days=10), **data)
        record = StaffRecord.objects.get()
        self.assertContains(self.client.get("/departments/staff/?status=renew"), "Languages")
        self.create("staff", expected=200, **data)
        data.update(status="ended", employee=self.people["admin"].pk)
        self.assertEqual(self.client.post(f"/departments/staff/{record.pk}/edit/", data).status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.employee, self.people["teacher"])
        self.assertTrue(record.employee.is_active)
        self.assertEqual(record.status, "ended")

    def test_leave_requires_independent_review_and_prevents_overlap(self):
        self.client.force_login(self.people["hr_officer"])
        data = dict(employee=self.people["teacher"].pk, category="annual", start_date=self.today, end_date=self.today)
        self.create("leave", **data)
        entry = Leave.objects.get()
        self.create("leave", expected=200, **data)
        self.act("leave", entry, "approved", 400)
        self.client.force_login(self.people["admin"])
        self.act("leave", entry, "approved")
        self.assertEqual(entry.reviewed_by, self.people["admin"])
        self.assertContains(self.client.get("/departments/leave/?status=approved"), "Annual")
        self.act("leave", entry, "declined", 400)

    def test_book_copy_can_be_issued_once_then_returned(self):
        self.client.force_login(self.people["librarian"])
        self.create("books", accession="ac01", title="Stories", author="Author")
        book = Book.objects.get()
        data = dict(book=book.pk, due_on=self.today)
        self.create("loans", expected=200, borrower=self.students[2].pk, **data)
        self.create("loans", borrower=self.students[0].pk, **data)
        self.create("loans", expected=200, borrower=self.students[1].pk, **data)
        loan = Loan.objects.get()
        self.assertNotContains(self.client.get("/departments/books/?status=available"), "Stories")
        Loan.objects.update(due_on=self.today - timedelta(days=1))
        self.assertContains(self.client.get("/departments/loans/?status=late"), "Stories")
        self.act("loans", loan, "returned")
        self.assertTrue(loan.returned_at)
        self.act("loans", loan, "returned", 400)
        self.assertContains(self.client.get("/departments/books/?status=available"), "Stories")
        self.create("loans", borrower=self.students[1].pk, **data)

    def test_stock_history_rejects_duplicate_and_over_issue(self):
        self.client.force_login(self.people["storekeeper"])
        self.create("items", code="PP", name="Paper", unit="reams", reorder_level=3)
        item = Item.objects.get()
        delivery = dict(item=item.pk, direction="receive", reference="A", quantity=5)
        self.create("movements", **delivery)
        self.create("movements", expected=200, **delivery)
        self.create("movements", expected=200, item=item.pk, direction="issue", reference="B", quantity=6)
        self.create("movements", item=item.pk, direction="issue", reference="B", quantity=2)
        item.refresh_from_db()
        self.assertEqual(item.balance, 3)
        self.assertEqual(list(Movement.objects.values_list("balance_after", flat=True)), [3, 5])
        self.assertContains(self.client.get("/departments/items/?status=low"), "Paper")
        self.assertContains(self.client.get("/departments/movements/?q=Paper"), "Balance 3")
        self.assertEqual(self.client.get("/departments/movements/1/edit/").status_code, 404)

    def test_transport_capacity_booking_and_lifecycle(self):
        driver = self.people["transport_officer"]
        self.client.force_login(driver)
        self.create("routes", name="North", stops="Market, school")
        self.create("vehicles", registration="ABC1", seats=1)
        data = dict(route=Route.objects.get().pk, vehicle=Vehicle.objects.get().pk, driver=driver.pk,
                    departure="2027-02-03T09:00", arrival="2027-02-03T09:45")
        self.create("trips", expected=200, passengers=[s.pk for s in self.students[:2]], **data)
        self.create("trips", expected=200, passengers=[self.students[2].pk], **data)
        self.create("trips", passengers=[self.students[0].pk], **data)
        self.create("trips", expected=200, passengers=[self.students[1].pk], **data)
        trip = Trip.objects.get()
        self.assertContains(self.client.get("/departments/trips/"), "One Learner")
        self.act("trips", trip, "completed", 400)
        self.act("trips", trip, "started")
        self.act("trips", trip, "completed")
        self.assertEqual(trip.status, "completed")

    def test_practitioner_privacy_and_follow_up(self):
        for key, role in [("clinic", "nurse"), ("counselling", "counsellor")]:
            self.client.force_login(self.people[role])
            slot = (timezone.localtime() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
            self.create(key, student=self.students[0].pk, scheduled_at=slot)
            self.create(key, expected=200, student=self.students[1].pk, scheduled_at=slot)
            visit = Appointment.objects.get(service=role)
            url = reverse("departments:register", args=[key])
            self.assertContains(self.client.get(url), "One Learner")
            self.client.force_login(self.people["admin"])
            self.assertEqual(self.client.get(url).status_code, 403)
            peer = User.objects.create_user(f"second-{role}", role=role, school=self.school)
            self.client.force_login(peer)
            self.assertNotContains(self.client.get(url), "One Learner")
            self.act(key, visit, "seen", 404)
            self.client.force_login(self.people[role])
            self.act(key, visit, "seen")
            follow = reverse("departments:follow_up", args=[key, visit.pk])
            response = self.client.post(follow, {"scheduled_at": "2028-01-01T10:00", "student": self.students[1].pk})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(visit.follow_up.student, visit.student)
            self.assertEqual(self.client.get(follow).status_code, 404)
        self.assertFalse(AuditLog.objects.filter(target_repr__contains="One Learner").exists())
        self.assertFalse(AuditLog.objects.filter(description__contains="One Learner").exists())

    def test_school_boundary_and_suspended_access(self):
        user = self.people["storekeeper"]
        self.client.force_login(user)
        other = Item.objects.create(school=self.other, code="XX", name="Hidden supply", unit="bags")
        self.assertNotContains(self.client.get("/departments/items/"), "Hidden supply")
        self.assertEqual(self.client.get(f"/departments/items/{other.pk}/edit/").status_code, 404)
        self.create("movements", expected=200, item=other.pk, direction="receive", quantity=3, reference="R")
        user.is_suspended = True
        user.save()
        self.assertEqual(self.client.get("/departments/items/").status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)
        user.is_suspended = False
        user.school = None
        user.save()
        self.client.force_login(user)
        self.assertEqual(self.client.get("/departments/items/").status_code, 403)
