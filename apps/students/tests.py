import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel
from apps.accounts.models import User
from apps.organisations.models import Campus, School

from .models import Enrollment, Student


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
