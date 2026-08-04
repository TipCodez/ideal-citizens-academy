import datetime

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Subject, TeacherAssignment, Term
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student


class RoleSeparatedDashboardTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Ideal Citizens Academy", code="ICA")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="MAIN")
        self.level = EducationLevel.objects.create(school=self.school, name="Primary", order=1)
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
        self.teacher = User.objects.create_user(
            username="role-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.admin = User.objects.create_user(
            username="role-admin", password="test-password", role="admin", school=self.school, campus=self.campus
        )
        self.assigned_class = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 1"
        )
        self.other_class = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 2"
        )
        self.subject = Subject.objects.create(school=self.school, name="Mathematics", code="MATH")
        TeacherAssignment.objects.create(
            school=self.school,
            academic_year=self.year,
            classroom=self.assigned_class,
            subject=self.subject,
            teacher=self.teacher,
        )
        self.assigned_student = self._student("ICA-001", "Assigned", "Learner", self.assigned_class)
        self.other_student = self._student("ICA-002", "Hidden", "Learner", self.other_class)

    def _student(self, number, first_name, last_name, classroom):
        student = Student.objects.create(
            school=self.school,
            campus=self.campus,
            admission_number=number,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=datetime.date(2018, 1, 1),
            gender="female",
            admission_date=datetime.date(2026, 8, 1),
        )
        Enrollment.objects.create(
            student=student,
            academic_year=self.year,
            classroom=classroom,
            enrolled_on=datetime.date(2026, 8, 1),
        )
        return student

    def test_teacher_receives_teaching_dashboard_and_navigation(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Teaching workspace")
        self.assertContains(response, "My classes")
        self.assertContains(response, "Timetable")
        self.assertNotContains(response, "School Setup")
        self.assertNotContains(response, "Users &amp; Roles")
        self.assertNotContains(response, "Start an application")
        self.assertEqual(response.context["stats"]["my_classes"], 1)
        self.assertEqual(response.context["stats"]["my_students"], 1)

    def test_responsive_shell_exposes_scrollable_sidebar_and_logout(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="app-sidebar"')
        self.assertContains(response, "ica-sidebar-scroll")
        self.assertContains(response, "ica-sidebar-footer")
        self.assertContains(response, 'aria-controls="app-sidebar"')
        self.assertContains(response, "Close navigation")
        self.assertContains(response, "Sign out")
        self.assertContains(response, "grid-cols-1 sm:grid-cols-2")

    def test_teacher_is_forbidden_from_administrative_routes(self):
        self.client.force_login(self.teacher)
        forbidden = [
            reverse("organisations:school_list"),
            reverse("accounts:user_list"),
            reverse("academics:year_list"),
            reverse("academics:teacher_assignment_list"),
            reverse("admissions:application_list"),
            reverse("audit:audit_list"),
        ]
        for url in forbidden:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_teacher_only_sees_students_from_assigned_classes(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("students:student_list"))
        self.assertContains(response, "Assigned Learner")
        self.assertNotContains(response, "Hidden Learner")
        self.assertEqual(
            self.client.get(reverse("students:student_detail", args=[self.other_student.pk])).status_code,
            404,
        )

    def test_admin_keeps_management_dashboard_and_access(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "School management")
        self.assertContains(response, "Users &amp; Roles")
        self.assertNotContains(response, "Teaching workspace")
        self.assertEqual(self.client.get(reverse("accounts:user_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("organisations:school_list")).status_code, 200)

    def test_every_other_role_receives_a_separate_role_workspace(self):
        expected_titles = {
            "headteacher": "Leadership overview",
            "academic_officer": "Academic operations",
            "student": "Student portal",
            "parent": "Family portal",
            "accountant": "Finance workspace",
            "hr_officer": "People operations",
            "librarian": "Library workspace",
            "receptionist": "Front desk &amp; admissions",
            "nurse": "School health workspace",
            "transport_officer": "Transport workspace",
            "storekeeper": "Stores workspace",
            "counsellor": "Counselling workspace",
            "auditor": "Audit &amp; compliance",
        }

        for index, (role, title) in enumerate(expected_titles.items()):
            user = User.objects.create_user(
                username=f"role-{index}",
                password="test-password",
                role=role,
                school=self.school,
                campus=self.campus,
            )
            self.client.force_login(user)
            response = self.client.get(reverse("dashboard:home"))
            with self.subTest(role=role):
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["dashboard_kind"], "role")
                self.assertContains(response, title)
                self.assertNotContains(response, "School management")
                self.assertNotContains(response, "Users &amp; Roles")
                self.assertEqual(self.client.get(reverse("accounts:user_list")).status_code, 403)
            self.client.logout()

    def test_parent_navigation_only_exposes_family_learning_tools(self):
        parent = User.objects.create_user(
            username="role-parent",
            password="test-password",
            role="parent",
            school=self.school,
            campus=self.campus,
        )
        self.client.force_login(parent)

        response = self.client.get(reverse("dashboard:home"))

        self.assertContains(response, "Family portal")
        self.assertContains(response, "My Children")
        self.assertContains(response, "Class timetable")
        self.assertContains(response, "Homework")
        self.assertNotContains(response, ">Guardians<", html=False)
        self.assertEqual(self.client.get(reverse("admissions:application_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("academics:timetable_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("academics:homework_list")).status_code, 200)
