import datetime

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Guardian, Student, StudentGuardian

from .models import AdmissionApplication, AdmissionOffer
from .services import convert_application


class AdmissionWorkflowTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Ideal Citizens Academy", code="ICA")
        self.other_school = School.objects.create(name="Other School", code="OTH")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="MAIN")
        self.other_campus = Campus.objects.create(school=self.other_school, name="Main", code="MAIN")
        self.level = EducationLevel.objects.create(school=self.school, name="Primary", order=1)
        self.other_level = EducationLevel.objects.create(school=self.other_school, name="Primary", order=1)
        self.year = AcademicYear.objects.create(
            school=self.school,
            name="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.other_year = AcademicYear.objects.create(
            school=self.other_school,
            name="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.classroom = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 1"
        )
        self.other_classroom = ClassRoom.objects.create(
            school=self.other_school, campus=self.other_campus, level=self.other_level, name="Basic 1"
        )
        self.receptionist = User.objects.create_user(
            username="reception", password="test-password", role="receptionist", school=self.school, campus=self.campus
        )
        self.headteacher = User.objects.create_user(
            username="head", password="test-password", role="headteacher", school=self.school, campus=self.campus
        )
        self.application = self._application()

    def _application(self, **overrides):
        values = {
            "school": self.school,
            "campus": self.campus,
            "academic_year": self.year,
            "preferred_class": self.classroom,
            "first_name": "Abena",
            "last_name": "Boateng",
            "date_of_birth": datetime.date(2018, 2, 14),
            "gender": "female",
            "guardian_first_name": "Akosua",
            "guardian_last_name": "Boateng",
            "guardian_relationship": "mother",
            "guardian_phone": "+233200000001",
        }
        values.update(overrides)
        return AdmissionApplication.objects.create(**values)

    def test_application_number_is_generated(self):
        self.assertRegex(self.application.application_number, r"^ICA-APP-\d{4}-[0-9A-F]{8}$")

    def test_list_and_detail_are_tenant_scoped(self):
        other = self._application(
            school=self.other_school,
            campus=self.other_campus,
            academic_year=self.other_year,
            preferred_class=self.other_classroom,
            first_name="Hidden",
            guardian_phone="+233200000002",
        )
        self.client.force_login(self.receptionist)
        response = self.client.get(reverse("admissions:application_list"))
        self.assertContains(response, "Abena Boateng")
        self.assertNotContains(response, "Hidden Boateng")
        self.assertEqual(self.client.get(reverse("admissions:application_detail", args=[other.pk])).status_code, 404)

    def test_receptionist_cannot_make_decision(self):
        self.application.status = AdmissionApplication.Status.SUBMITTED
        self.application.save(update_fields=["status"])
        self.client.force_login(self.receptionist)
        response = self.client.get(reverse("admissions:application_decide", args=[self.application.pk]))
        self.assertEqual(response.status_code, 403)

    @override_settings(PUBLIC_BASE_URL="https://school.example.org")
    def test_complete_view_workflow_converts_without_reentry(self):
        from apps.notifications.worker import drain

        self.application.guardian_email = "family@example.org"
        self.application.save()
        self.client.force_login(self.receptionist)
        response = self.client.post(reverse("admissions:application_submit", args=[self.application.pk]))
        self.assertEqual(response.status_code, 302)
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, AdmissionApplication.Status.SUBMITTED)
        self.assertIsNotNone(self.application.submitted_at)

        self.client.force_login(self.headteacher)
        response = self.client.post(
            reverse("admissions:application_decide", args=[self.application.pk]),
            {
                "decision": "approved",
                "reason": "Meets entry requirements.",
                "conditions": "Submit original birth certificate.",
                "expires_on": (timezone.localdate() + datetime.timedelta(days=7)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, AdmissionApplication.Status.APPROVED)
        self.assertTrue(hasattr(self.application, "offer"))
        drain()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Admission offer", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["family@example.org"])
        self.assertEqual(
            self.client.get(reverse("admissions:application_detail", args=[self.application.pk])).status_code,
            200,
        )

        self.client.force_login(self.receptionist)
        response = self.client.post(
            reverse("admissions:offer_accept", args=[self.application.pk]),
            {"accepted_by_name": "Akosua Boateng", "confirm": "on"},
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.post(reverse("admissions:application_convert", args=[self.application.pk]))
        self.assertEqual(response.status_code, 302)

        self.application.refresh_from_db()
        student = self.application.converted_student
        self.assertEqual(self.application.status, AdmissionApplication.Status.CONVERTED)
        self.assertEqual(student.full_name, "Abena Boateng")
        self.assertEqual(student.user.username, student.admission_number)
        self.assertRegex(student.index_number, r"^[A-Z]{3}[0-9]{6}$")
        self.assertTrue(student.user.must_change_password)
        self.assertEqual(Guardian.objects.get().user.role, "parent")
        self.assertEqual(Student.objects.count(), 1)
        self.assertEqual(Guardian.objects.count(), 1)
        self.assertEqual(StudentGuardian.objects.filter(student=student, is_primary=True).count(), 1)
        self.assertEqual(Enrollment.objects.filter(student=student, classroom=self.classroom).count(), 1)

        same_student, created = convert_application(self.application, self.receptionist)
        self.assertFalse(created)
        self.assertEqual(same_student.pk, student.pk)
        drain()
        self.assertEqual(sum("Admission confirmed" in msg.subject for msg in mail.outbox), 1)
        self.assertEqual(Student.objects.count(), 1)

    def test_verified_guardian_is_reused_without_replacing_credentials(self):
        parent = User.objects.create_user("known", role="parent", school=self.school, password="Private-password-482")
        guardian = Guardian.objects.create(
            school=self.school, first_name="Akosua", last_name="Boateng", phone=self.application.guardian_phone,
            user=parent,
        )
        self.application.status = AdmissionApplication.Status.APPROVED
        self.application.save()
        AdmissionOffer.objects.create(
            application=self.application, reference="Accepted", expires_on=timezone.localdate(),
            accepted_at=timezone.now(), accepted_by_name="Akosua Boateng",
        )
        with self.assertRaisesMessage(ValidationError, "Confirm the matching guardian"):
            convert_application(self.application, self.headteacher)
        self.assertFalse(Student.objects.exists())
        student, created = convert_application(self.application, self.headteacher, guardian.pk)
        self.assertTrue(created)
        self.assertEqual(student.guardian_links.get().guardian_id, guardian.pk)
        self.assertEqual(User.objects.get(pk=parent.pk).password, parent.password)
        self.assertEqual(Guardian.objects.count(), 1)

    def test_conversion_requires_accepted_offer(self):
        self.application.status = AdmissionApplication.Status.APPROVED
        self.application.save(update_fields=["status"])
        AdmissionOffer.objects.create(
            application=self.application,
            reference=f"{self.application.application_number}-OFFER",
            expires_on=datetime.date(2026, 10, 1),
        )
        with self.assertRaisesMessage(ValidationError, "must be accepted"):
            convert_application(self.application, self.receptionist)
        self.assertEqual(Student.objects.count(), 0)

    def test_failed_conversion_rolls_back_all_records(self):
        broken = self._application(preferred_class=self.other_classroom, status=AdmissionApplication.Status.APPROVED)
        AdmissionOffer.objects.create(
            application=broken,
            reference=f"{broken.application_number}-OFFER",
            expires_on=datetime.date(2026, 10, 1),
            accepted_at=timezone.now(),
            accepted_by_name="Akosua Boateng",
        )
        with self.assertRaises(ValidationError):
            convert_application(broken, self.receptionist)
        self.assertEqual(Student.objects.count(), 0)
        self.assertEqual(Guardian.objects.count(), 0)
        self.assertEqual(Enrollment.objects.count(), 0)
