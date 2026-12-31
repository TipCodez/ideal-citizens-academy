from datetime import timedelta
from io import BytesIO

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel
from apps.accounts.models import User
from apps.notifications.models import Notice
from apps.notifications.services import notify_notice
from apps.notifications.worker import drain
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student

from .models import StudentCard, StudentPreferences, StudentRequest


@override_settings(PUBLIC_BASE_URL="https://school.example.org",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SelfServiceTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(code="ICA", name="Test Academy")
        self.other = School.objects.create(code="OTH", name="Other School")
        campus = Campus.objects.create(school=self.school, name="Main", code="M")
        self.admin = User.objects.create_user("head", school=self.school, role="headteacher")
        self.finance = User.objects.create_user("cashier", school=self.school, role="accountant")
        self.officer = User.objects.create_user("academic", school=self.school, role="academic_officer")
        self.outside = User.objects.create_user("outsider", school=self.other, role="admin")
        self.today = timezone.localdate()
        self.year = AcademicYear.objects.create(
            school=self.school, name="Current", start_date=self.today - timedelta(days=15),
            end_date=self.today + timedelta(days=90), status="active",
        )
        level = EducationLevel.objects.create(school=self.school, name="Basic", order=1)
        classroom = ClassRoom.objects.create(school=self.school, campus=campus, level=level, name="JHS 1")
        self.password = "Start-here.379!"
        self.users = []
        for n in range(2):
            account = User.objects.create_user(
                f"student{n}", role="student", school=self.school, password=self.password,
                email=f"student{n}@example.org",
            )
            self.users.append(account)
            student = Student.objects.create(
                school=self.school, campus=campus, first_name="Private", last_name=f"Learner{n}",
                gender="female", user=account, date_of_birth="2016-05-01", admission_date=self.today,
                admission_number=f"A{n}",
            )
            Enrollment.objects.create(student=student, classroom=classroom, academic_year=self.year,
                                      enrolled_on=self.today)
        self.user, self.peer = self.users
        self.student = self.user.student_profile
        self.client.force_login(self.user)
        self.requests = reverse("dashboard:requests")
        self.security = reverse("dashboard:security")

    def test_issue_verify_pdf_revoke_and_replace(self):
        issue = reverse("dashboard:issue_card", args=[self.student.pk])
        card_url = reverse("dashboard:card")
        pdf = reverse("dashboard:card_pdf")
        self.assertContains(self.client.get(card_url), "No active student ID")
        self.assertEqual(self.client.post(issue).status_code, 403)
        self.client.force_login(self.outside)
        self.assertEqual(self.client.get(issue).status_code, 404)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(issue), "Issue verified ID")
        photo = BytesIO()
        Image.new("RGB", (90, 130), "navy").save(photo, "PNG")

        def create(revision):
            return self.client.post(issue, {
                "revision": revision, "action": "issue", "confirmed": "on",
                "official": SimpleUploadedFile("photo.png", photo.getvalue()),
                "valid_until": self.year.end_date.isoformat(),
            })

        self.assertEqual(create("new").status_code, 302)
        card = StudentCard.objects.get()
        verify = reverse("dashboard:verify_card", args=[card.token])
        public = Client().get(verify)
        self.assertContains(public, "Valid card")
        self.assertContains(public, card.card_number)
        for private in (self.student.full_name, self.student.index_number, self.user.email, "2016-05-01"):
            self.assertNotContains(public, private)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(card_url), "data:image/svg+xml;base64,")
        self.assertTrue(b"".join(self.client.get(pdf).streaming_content).startswith(b"%PDF"))
        self.client.force_login(self.peer)
        self.assertEqual(self.client.get(pdf).status_code, 404)
        self.client.force_login(self.admin)
        self.client.post(issue, {"revision": str(card.token), "action": "revoke"})
        self.assertEqual(Client().get(verify).status_code, 404)
        card.refresh_from_db()
        self.assertEqual(create(str(card.token)).status_code, 302)
        card.refresh_from_db()
        self.assertTrue(card.valid)
        self.assertEqual(Client().get(verify).status_code, 404)
        self.student.status = "withdrawn"
        self.student.save()
        self.assertEqual(Client().get(reverse("dashboard:verify_card", args=[card.token])).status_code, 404)

    def test_card_requires_valid_portrait_and_current_dates(self):
        self.client.force_login(self.admin)
        issue = reverse("dashboard:issue_card", args=[self.student.pk])
        response = self.client.post(issue, {
            "revision": "new", "action": "issue", "confirmed": "on",
            "official": SimpleUploadedFile("photo.png", b"not a portrait"),
            "valid_until": self.today.isoformat(),
        })
        self.assertContains(response, "Select a valid JPEG")
        self.assertFalse(StudentCard.objects.exists())
        card = StudentCard.objects.create(student=self.student, enrollment=self.student.enrollments.get(),
                                          official_photo=b"expired", valid_until=self.today - timedelta(days=1))
        self.assertEqual(Client().get(reverse("dashboard:verify_card", args=[card.token])).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("dashboard:card_pdf")).status_code, 404)

    def test_department_scope_staff_response_and_closed_status(self):
        payload = {"subject": "Receipt missing", "description": "Private payment details", "category": "payment"}
        self.assertContains(self.client.get(self.requests), "New request")
        self.client.post(self.requests, payload)
        self.client.post(self.requests, payload)
        ticket = StudentRequest.objects.get()
        url = reverse("dashboard:request_detail", args=[ticket.pk])
        self.assertContains(self.client.get(url), "Finance")
        for other in (self.officer, self.outside, self.peer):
            self.client.force_login(other)
            self.assertNotContains(self.client.get(self.requests), payload["subject"])
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.finance)
        self.assertContains(self.client.get(url), payload["subject"])
        revision = ticket.updated_at.isoformat()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {"status": "review", "revision": revision, "message": "Checking your payment"})
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertNotIn("payment", mail.outbox[0].body)
        self.client.post(url, {"status": "resolved", "revision": revision, "message": "Stale reply"})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "review")
        self.assertEqual(ticket.assigned_to, self.finance)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url), "Checking your payment")
        alerts = reverse("dashboard:alerts")
        page = self.client.get(alerts)
        self.assertContains(page, str(ticket))
        self.assertRedirects(self.client.post(alerts, {"key": page.context["page"][0]["key"]}), url)
        self.client.post(url, {"status": "resolved", "revision": ticket.updated_at.isoformat(), "message": "Thank you"})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "review")
        self.client.force_login(self.finance)
        self.client.post(url, {"status": "resolved", "revision": ticket.updated_at.isoformat(), "message": "Fixed"})
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url), "This request is closed")
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_correction_request_does_not_change_records(self):
        self.client.post(self.requests, {"category": "personal", "subject": "Please update DOB",
                                         "description": "Please review my birth certificate."})
        ticket = StudentRequest.objects.get()
        self.assertEqual(ticket.department, "School administration")
        self.student.refresh_from_db()
        self.assertEqual(self.student.date_of_birth.isoformat(), "2016-05-01")
        self.client.force_login(self.finance)
        self.assertEqual(self.client.get(reverse("dashboard:request_detail", args=[ticket.pk])).status_code, 404)

    def test_academic_requests_and_muted_support_email(self):
        self.client.post(self.security, {"action": "preferences"})
        self.client.post(self.requests, {"category": "result", "subject": "Missing grade",
                                         "description": "Please review my term report."})
        ticket = StudentRequest.objects.get()
        url = reverse("dashboard:request_detail", args=[ticket.pk])
        self.client.force_login(self.finance)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.officer)
        self.assertContains(self.client.get(url), "Missing grade")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {"status": "review", "revision": ticket.updated_at.isoformat(),
                                   "message": "Reviewing your report."})
        self.assertEqual(len(mail.outbox), 0)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("dashboard:alerts")), str(ticket))
        self.assertContains(self.client.get(url), "Reviewing your report.")

    def test_security_sign_out_and_change_password(self):
        other = Client()
        other.force_login(self.user)
        self.assertContains(self.client.get(self.security), "Notification preferences")
        self.client.post(self.security, {"action": "sessions", "current_password": "incorrect"})
        self.assertEqual(other.get(self.security).status_code, 200)
        self.client.post(self.security, {"action": "sessions", "current_password": self.password})
        self.assertEqual(other.get(self.security).status_code, 302)
        self.assertEqual(self.client.get(self.security).status_code, 200)
        other.force_login(User.objects.get(pk=self.user.pk))
        self.assertEqual(other.get(self.security).status_code, 200)
        new_password = "Changed.Valid-4703!"
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.security, {"action": "password", "old_password": self.password,
                                             "new_password1": new_password, "new_password2": new_password})
        self.assertEqual(other.get(self.security).status_code, 302)
        self.assertEqual(self.client.get(self.security).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertNotIn(new_password, mail.outbox[0].body)

    def test_preferences_rechecked_before_delivery(self):
        notice = Notice.objects.create(school=self.school, title="School play", audience="students",
                                       body="Tomorrow", published_at=timezone.now())
        notify_notice(notice)
        self.client.post(self.security, {"action": "preferences", "email_results": "on"})
        prefs = StudentPreferences.objects.get(account=self.user)
        self.assertFalse(prefs.email_notices)
        self.assertTrue(prefs.email_results)
        self.assertEqual(drain(), {"skipped": 1, "sent": 1})
        self.assertEqual(mail.outbox[0].to, [self.peer.email])
        self.assertContains(self.client.get(reverse("dashboard:alerts")), notice.title)
        self.client.force_login(self.finance)
        self.assertEqual(self.client.get(self.security).status_code, 404)
