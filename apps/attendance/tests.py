import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Subject, TeacherAssignment, Term
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student

from .models import AttendanceRecord, AttendanceSession


class AttendanceWorkflowTests(TestCase):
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
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name="Term 1",
            sequence=1,
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2026, 12, 15),
            status="active",
        )
        self.classroom = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 1"
        )
        self.other_classroom = ClassRoom.objects.create(
            school=self.other_school, campus=self.other_campus, level=self.other_level, name="Basic 1"
        )
        self.teacher = User.objects.create_user(
            username="teacher", password="test-password", role="class_teacher", school=self.school, campus=self.campus
        )
        self.unassigned_teacher = User.objects.create_user(
            username="other-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.admin = User.objects.create_user(
            username="admin-att", password="test-password", role="admin", school=self.school, campus=self.campus
        )
        self.classroom.class_teacher = self.teacher
        self.classroom.save(update_fields=["class_teacher"])
        self.students = [self._student("ICA-001", "Ama", "Mensah"), self._student("ICA-002", "Kojo", "Owusu")]

    def _student(self, admission_number, first_name, last_name):
        student = Student.objects.create(
            school=self.school,
            campus=self.campus,
            admission_number=admission_number,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=datetime.date(2018, 1, 1),
            gender="female" if first_name == "Ama" else "male",
            admission_date=datetime.date(2026, 8, 1),
        )
        Enrollment.objects.create(
            student=student,
            academic_year=self.year,
            classroom=self.classroom,
            enrolled_on=datetime.date(2026, 8, 1),
        )
        return student

    def _create_session(self):
        session = AttendanceSession.objects.create(
            school=self.school,
            campus=self.campus,
            term=self.term,
            classroom=self.classroom,
            date=datetime.date(2026, 8, 2),
            created_by=self.teacher,
        )
        for student in self.students:
            AttendanceRecord.objects.create(session=session, student=student, created_by=self.teacher)
        return session

    def test_create_register_populates_active_class_enrollments(self):
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("attendance:session_create"),
            {
                "school": self.school.pk,
                "campus": self.campus.pk,
                "term": self.term.pk,
                "classroom": self.classroom.pk,
                "date": "2026-08-02",
            },
        )
        self.assertEqual(response.status_code, 302)
        session = AttendanceSession.objects.get()
        self.assertEqual(session.records.count(), 2)
        self.assertEqual(set(session.records.values_list("student_id", flat=True)), {item.pk for item in self.students})

    def test_unassigned_teacher_cannot_access_register(self):
        session = self._create_session()
        self.client.force_login(self.unassigned_teacher)
        response = self.client.get(reverse("attendance:register", args=[session.pk]))
        self.assertEqual(response.status_code, 404)

    def test_invalid_late_mark_does_not_partially_save_register(self):
        session = self._create_session()
        first, second = list(session.records.all())
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("attendance:register", args=[session.pk]),
            {
                f"status_{first.pk}": "present",
                f"status_{second.pk}": "late",
                f"arrival_{first.pk}": "",
                f"arrival_{second.pk}": "",
                f"note_{first.pk}": "",
                f"note_{second.pk}": "Bus delay",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(session.records.exclude(status=AttendanceRecord.Status.UNMARKED).exists())

    def test_mark_submit_and_lock_workflow(self):
        session = self._create_session()
        first, second = list(session.records.all())
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("attendance:register", args=[session.pk]),
            {
                f"status_{first.pk}": "present",
                f"status_{second.pk}": "absent",
                f"arrival_{first.pk}": "",
                f"arrival_{second.pk}": "",
                f"note_{first.pk}": "",
                f"note_{second.pk}": "Guardian called",
            },
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.post(reverse("attendance:session_submit", args=[session.pk]))
        self.assertEqual(response.status_code, 302)
        session.refresh_from_db()
        self.assertEqual(session.status, AttendanceSession.Status.SUBMITTED)
        self.assertEqual(session.absent_count, 1)

        response = self.client.post(
            reverse("attendance:register", args=[session.pk]), {f"status_{first.pk}": "absent"}
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.admin)
        response = self.client.post(reverse("attendance:session_lock", args=[session.pk]))
        self.assertEqual(response.status_code, 302)
        session.refresh_from_db()
        self.assertEqual(session.status, AttendanceSession.Status.LOCKED)

    def test_submit_rejects_unmarked_learners(self):
        session = self._create_session()
        self.client.force_login(self.teacher)
        self.client.post(reverse("attendance:session_submit", args=[session.pk]))
        session.refresh_from_db()
        self.assertEqual(session.status, AttendanceSession.Status.DRAFT)

    def test_teacher_assignment_rejects_cross_tenant_teacher(self):
        subject = Subject.objects.create(school=self.school, name="Mathematics", code="MATH")
        outsider = User.objects.create_user(
            username="outsider", password="test-password", role="teacher", school=self.other_school, campus=self.other_campus
        )
        assignment = TeacherAssignment(
            school=self.school,
            academic_year=self.year,
            classroom=self.classroom,
            subject=subject,
            teacher=outsider,
        )
        with self.assertRaises(ValidationError):
            assignment.full_clean()
