import datetime
from importlib import import_module
from types import SimpleNamespace

from django.core import mail
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel
from apps.accounts.models import User
from apps.organisations.models import Campus, School

from .models import Enrollment, Guardian, Student, StudentGuardian


class StudentSecurityAndEnrollmentTests(TestCase):
    def setUp(self):
        self.school_a = School.objects.create(name="School A", code="A")
        self.school_b = School.objects.create(name="School B", code="B")
        self.campus_a = Campus.objects.create(school=self.school_a, name="A Main", code="MAIN")
        self.campus_b = Campus.objects.create(school=self.school_b, name="B Main", code="MAIN")
        self.level_a = EducationLevel.objects.create(school=self.school_a, name="Primary", order=1)
        self.level_b = EducationLevel.objects.create(school=self.school_b, name="Primary", order=1)
        self.year_a = AcademicYear.objects.create(
            school=self.school_a,
            name="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.year_b = AcademicYear.objects.create(
            school=self.school_b,
            name="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.class_a = ClassRoom.objects.create(
            school=self.school_a, campus=self.campus_a, level=self.level_a, name="Basic 1"
        )
        self.class_b = ClassRoom.objects.create(
            school=self.school_b, campus=self.campus_b, level=self.level_b, name="Basic 1"
        )
        self.admin_a = User.objects.create_user(
            username="admin-a", password="test-password", role="admin", school=self.school_a, campus=self.campus_a
        )
        self.teacher_a = User.objects.create_user(
            username="teacher-a", password="test-password", role="teacher", school=self.school_a, campus=self.campus_a
        )
        self.student_a = Student.objects.create(
            school=self.school_a,
            campus=self.campus_a,
            admission_number="A-001",
            first_name="Ama",
            last_name="Mensah",
            date_of_birth=datetime.date(2018, 5, 10),
            gender="female",
            admission_date=datetime.date(2026, 9, 1),
        )
        self.student_b = Student.objects.create(
            school=self.school_b,
            campus=self.campus_b,
            admission_number="B-001",
            first_name="Kojo",
            last_name="Owusu",
            date_of_birth=datetime.date(2018, 4, 10),
            gender="male",
            admission_date=datetime.date(2026, 9, 1),
        )

    def test_student_list_is_tenant_scoped(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("students:student_list"))
        self.assertContains(response, "Ama Mensah")
        self.assertNotContains(response, "Kojo Owusu")

    def test_cross_tenant_student_detail_is_not_found(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("students:student_detail", args=[self.student_b.pk]))
        self.assertEqual(response.status_code, 404)

    def test_teacher_cannot_edit_student(self):
        self.client.force_login(self.teacher_a)
        response = self.client.get(reverse("students:student_edit", args=[self.student_a.pk]))
        self.assertEqual(response.status_code, 403)

    def test_enrollment_rejects_cross_tenant_class(self):
        enrollment = Enrollment(
            student=self.student_a,
            academic_year=self.year_a,
            classroom=self.class_b,
            enrolled_on=datetime.date(2026, 9, 1),
        )
        with self.assertRaises(ValidationError):
            enrollment.full_clean()

    def test_classroom_count_uses_active_enrollments(self):
        Enrollment.objects.create(
            student=self.student_a,
            academic_year=self.year_a,
            classroom=self.class_a,
            enrolled_on=datetime.date(2026, 9, 1),
        )
        self.assertEqual(self.class_a.enrolled_count, 1)


class IndexBackfillTests(TestCase):
    def test_existing_learners_in_order_shared_prefix_and_next_serial(self):
        migration = import_module("apps.students.migrations.0005_indexsequence_student_index_number_emailchange_and_more")
        pupils = []
        for number, code in enumerate(["ICA", "ICA-B"]):
            school = School.objects.create(name=code, code=code)
            campus = Campus.objects.create(school=school, name="Main", code="MAIN")
            pupils.append(Student(
                school=school, campus=campus, admission_number=f"old-{number}",
                first_name="Test", last_name="Pupil", date_of_birth="2016-01-01",
                gender="female", admission_date=f"2026-01-0{2-number}",
            ))
        Student.objects.bulk_create(pupils)
        for _ in range(2):
            migration.backfill(apps, SimpleNamespace(connection=connection))
        self.assertEqual(list(Student.objects.order_by("pk").values_list("index_number", flat=True)),
                         ["ICA000226", "ICA000126"])
        new = Student.objects.create(
            school=school, campus=campus, admission_number="new", first_name="Test", last_name="New",
            date_of_birth="2016-01-01", gender="female", admission_date="2026-03-01",
        )
        self.assertEqual(new.index_number, "ICA000326")


class GuardianIntakeTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Academy", code="AC")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="MAIN")
        self.head = User.objects.create_user("head", role="headteacher", school=self.school)
        self.client.force_login(self.head)
        self.url = reverse("students:student_create")
        self.learner = {
            "school": self.school.pk, "campus": self.campus.pk, "first_name": "Ama", "last_name": "Brown",
            "date_of_birth": "2018-05-10", "admission_number": "AC01", "admission_date": "2026-09-01",
            "gender": "female", "status": "active",
        }
        self.contact = {
            "guardian-first_name": "Abena", "guardian-last_name": "Brown", "guardian-phone": "0200000000",
            "guardian-email": "abena@example.org", "relationship": "mother", "receives_academic_updates": "on",
        }

    def test_headteacher_registers_family_and_reuses_guardian_for_sibling(self):
        page = self.client.get("/")
        for name in ["students:student_create", "students:guardian_list", "admissions:application_create"]:
            self.assertContains(page, reverse(name))
        self.assertContains(self.client.get(self.url), "Primary guardian")
        response = self.client.post(self.url, {**self.learner, **self.contact}, follow=True)
        self.assertContains(response, "Abena Brown")
        link = StudentGuardian.objects.get()
        self.assertTrue(link.is_primary)
        self.assertFalse(link.can_pick_up)
        self.assertFalse(link.receives_financial_updates)
        self.assertTrue(link.receives_academic_updates)
        self.assertEqual(link.guardian.school, self.school)
        self.assertEqual(link.guardian.email, "abena@example.org")
        self.assertEqual(link.student.user.username, "AC01")
        self.assertEqual(link.guardian.user.role, "parent")
        self.assertFalse(link.guardian.user.has_usable_password())
        self.assertContains(response, "Portal access")
        sibling = {**self.learner, "first_name": "Kojo", "gender": "male", "admission_number": "AC02"}
        self.assertContains(self.client.post(self.url, {**sibling, **self.contact}), "already exists")
        self.assertEqual(Student.objects.count(), 1)
        response = self.client.post(self.url, {**sibling, "guardian": link.guardian_id, "relationship": "mother"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Guardian.objects.count(), 1)
        self.assertEqual(link.guardian.student_links.filter(is_primary=True).count(), 2)
        self.assertEqual(User.objects.filter(role="parent").count(), 1)
        self.assertEqual(Student.objects.get(admission_number="AC02").user.username, "AC02")
        page = self.client.get(reverse("students:guardian_list"))
        self.assertContains(page, "Ama Brown")
        self.assertContains(page, "Kojo Brown")

    @override_settings(PUBLIC_BASE_URL="https://school.example.org")
    def test_family_registration_sends_account_and_admission_notices(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {
                **self.learner, **self.contact, "recovery_email": "learner@example.org",
            })
        for subject in ("portal account", "Admission confirmed"):
            sent = [msg.to for msg in mail.outbox if subject in msg.subject]
            self.assertCountEqual(sent, [["learner@example.org"], ["abena@example.org"]])

    def test_registration_keeps_student_recovery_separate_from_guardian(self):
        response = self.client.post(self.url, {
            **self.learner, **self.contact, "recovery_email": "student@example.org",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Student.objects.get().user.email, "student@example.org")
        self.assertEqual(Guardian.objects.get().user.email, self.contact["guardian-email"])

    def test_invalid_guardian_or_learner_never_leaves_partial_records(self):
        other = School.objects.create(name="Other", code="X")
        foreign = Guardian.objects.create(school=other, first_name="Foreign", last_name="Guardian", phone="123")
        self.assertNotContains(self.client.get(self.url), "Foreign Guardian")
        for change in [
            {"guardian-phone": ""}, {"guardian-email": "invalid"}, {"relationship": ""},
            {"guardian": foreign.pk}, {"gender": "other"}, {"admission_number": ""},
        ]:
            response = self.client.post(self.url, {**self.learner, **self.contact, **change})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(Student.objects.exists())
            self.assertFalse(Guardian.objects.filter(school=self.school).exists())

    def test_repair_missing_link_and_block_repeated_link(self):
        data = {**self.learner, "school": self.school, "campus": self.campus}
        student = Student.objects.create(**data)
        self.assertContains(self.client.get("/"), "1 student without a guardian")
        missing = reverse("students:student_list") + "?guardian=missing"
        url = reverse("students:guardian_link", args=[student.pk])
        self.assertContains(self.client.get(missing), url)
        self.assertEqual(self.client.post(url, self.contact).status_code, 302)
        self.assertTrue(student.guardian_links.get().is_primary)
        self.assertQuerySetEqual(self.client.get(missing).context["students"], [])
        self.assertContains(self.client.get("/"), "0 students without a guardian")
        page = self.client.post(url, {"guardian": Guardian.objects.get().pk, "relationship": "mother"})
        self.assertIn("guardian", page.context["link_form"].errors)
        self.assertEqual(student.guardian_links.count(), 1)

    def test_parent_account_link_requires_admin_and_same_school(self):
        self.client.post(self.url, {**self.learner, **self.contact})
        guardian = Guardian.objects.get()
        initial_user_id = guardian.user_id
        self.assertIsNotNone(initial_user_id)
        url = reverse("students:guardian_edit", args=[guardian.pk])
        parent = User.objects.create_user("parent", role="parent", school=self.school)
        form = {"first_name": guardian.first_name, "last_name": guardian.last_name, "phone": guardian.phone}
        self.assertNotContains(self.client.get(url), "Parent portal account")
        self.client.post(url, {**form, "user": parent.pk})
        guardian.refresh_from_db()
        self.assertEqual(guardian.user_id, initial_user_id)
        self.client.force_login(User.objects.create_user("admin", role="admin", school=self.school))
        wrong = User.objects.create_user("foreign", role="parent", school=School.objects.create(code="B", name="B"))
        for account in [self.head, wrong]:
            response = self.client.post(url, {**form, "user": account.pk})
            self.assertIn("user", response.context["form"].errors)
        self.assertEqual(self.client.post(url, {**form, "user": parent.pk}).status_code, 302)
        self.client.force_login(parent)
        self.assertContains(self.client.get(reverse("students:student_list")), "Ama Brown")
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_both_intake_forms_offer_only_male_and_female(self):
        for url in [self.url, reverse("admissions:application_create")]:
            form = self.client.get(url).context["form"]
            self.assertEqual({k for k, _ in form.fields["gender"].choices if k}, {"male", "female"})
            with self.assertRaises(ValidationError):
                form.fields["gender"].clean("other")
