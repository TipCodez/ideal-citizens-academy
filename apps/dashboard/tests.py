import datetime

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import (
    AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, Subject, TeacherAssignment, Term, TimetableEntry,
)
from apps.accounts.models import User
from apps.assessments.models import Assessment, AssessmentScore, ReportCard
from apps.audit.models import AuditLog
from apps.dashboard.models import DepartmentTask
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student, Guardian, StudentGuardian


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

    def test_department_login_and_task_lifecycle(self):
        activities = {
            "librarian": "Loan return", "hr_officer": "Leave review", "nurse": "Clinic appointment",
            "counsellor": "Appointment", "transport_officer": "Vehicle check", "storekeeper": "Stock count",
        }
        for role, activity in activities.items():
            with self.subTest(role=role):
                user = User.objects.create_user(role, password="test-password", role=role, school=self.school)
                page = self.client.post(reverse("accounts:login"), {
                    "username": role, "password": "test-password",
                }, follow=True)
                self.assertContains(page, activity)
                self.assertNotContains(page, "Users &amp; Roles")
                response = self.client.post("/", {
                    "activity": activity, "due_on": timezone.localdate(), "reference": "ABC123",
                    "owner": self.teacher.pk, "role": "admin",
                }, follow=True)
                task = DepartmentTask.objects.get(owner=user, role=role, school=self.school)
                self.assertEqual(task.reference, "" if role in {"nurse", "counsellor"} else "ABC123")
                self.assertNotContains(response, "Role separation active")
                self.assertEqual([m["value"] for m in response.context["metrics"]], [1, 0, 1, 0])
                url = reverse("dashboard:update_task", args=[task.pk])
                self.assertEqual(self.client.get(url).status_code, 405)
                self.client.post(url, {"action": "complete"})
                self.assertContains(self.client.get("/?list=done"), "Reopen")
                self.client.post(url, {"action": "reopen"})
                task.refresh_from_db()
                self.assertIsNone(task.completed_at)
                self.client.logout()
        self.assertFalse(AuditLog.objects.filter(target_repr__contains="ABC123").exists())

    def test_open_task_filters_and_pagination(self):
        user = User.objects.create_user("staff", role="librarian", school=self.school)
        self.client.force_login(user)
        for offset, count in [(-1, 11), (0, 1), (1, 1)]:
            for index in range(count):
                DepartmentTask.objects.create(
                    owner=user, role=user.role, school=self.school, activity="Loan return",
                    reference=f"ID-{offset}-{index}", due_on=timezone.localdate() + datetime.timedelta(days=offset),
                )
        page = self.client.get("/?list=overdue")
        self.assertEqual([m["value"] for m in page.context["metrics"]], [13, 11, 1, 0])
        self.assertContains(page, "?list=overdue&amp;page=2#tasks")
        self.assertNotContains(page, "ID-0-0")
        self.assertContains(self.client.get("/?list=overdue&page=2"), "ID--1-10")
        self.assertContains(self.client.get("/?list=today"), "ID-0-0")

    def test_task_scope_and_validation(self):
        staff = User.objects.create_user("desk", role="librarian", school=self.school)
        self.client.force_login(staff)
        self.client.post("/", {"activity": "Vehicle check", "due_on": timezone.localdate()})
        self.assertFalse(DepartmentTask.objects.exists())
        other_school = School.objects.create(name="Another school", code="ALT")
        colleague = User.objects.create_user("other", role="librarian", school=self.school)
        for owner, school, role in [
            (colleague, self.school, staff.role), (staff, other_school, staff.role), (staff, self.school, "nurse"),
        ]:
            task = DepartmentTask.objects.create(
                owner=owner, school=school, role=role, due_on=timezone.localdate(), activity="Hidden activity",
            )
            url = reverse("dashboard:update_task", args=[task.pk])
            self.assertEqual(self.client.post(url, {"action": "complete"}).status_code, 404)
        page = self.client.get("/")
        self.assertNotContains(page, "Hidden activity")
        self.assertNotContains(page, "Another school")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post("/", {}).status_code, 403)
        self.assertEqual(self.client.post(url, {"action": "complete"}).status_code, 403)
        staff.school = None
        staff.save()
        self.client.force_login(staff)
        self.assertContains(self.client.get("/"), "assign your school")
        self.assertEqual(self.client.post("/", {}).status_code, 403)

    def test_only_admin_can_link_an_eligible_student_account(self):
        account = User.objects.create_user("learner", role="student", school=self.school)
        other = School.objects.create(name="Another school", code="ALT")
        wrong = User.objects.create_user("outsider", role="student", school=other)
        learner = self.assigned_student
        url = reverse("students:student_edit", args=[learner.pk])
        data = {
            "school": self.school.pk, "campus": self.campus.pk, "admission_number": learner.admission_number,
            "first_name": learner.first_name, "last_name": learner.last_name, "date_of_birth": learner.date_of_birth,
            "gender": learner.gender, "status": learner.status, "admission_date": learner.admission_date,
            "user": account.pk,
        }
        self.client.force_login(User.objects.create_user("front", role="receptionist", school=self.school))
        self.assertNotContains(self.client.get(url), "Student portal account")
        self.client.post(url, data)
        learner.refresh_from_db()
        self.assertIsNone(learner.user_id)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "@learner")
        for invalid in [wrong, self.teacher]:
            page = self.client.post(url, {**data, "user": invalid.pk})
            self.assertIn("user", page.context["form"].errors)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        learner.refresh_from_db()
        self.assertEqual(learner.user, account)
        self.assertNotContains(self.client.get(reverse("students:student_edit", args=[self.other_student.pk])), "@learner")

    def test_parent_academic_permission_applies_to_dashboard_homework_and_timetable(self):
        parent = User.objects.create_user("family", role="parent", school=self.school)
        guardian = Guardian.objects.create(
            school=self.school, first_name="Family", last_name="One", phone="111", user=parent,
        )
        another = Guardian.objects.create(school=self.school, first_name="Private", last_name="Two", phone="222")
        StudentGuardian.objects.create(student=self.assigned_student, guardian=another, relationship="father")
        link = StudentGuardian.objects.create(
            student=self.assigned_student, guardian=guardian, relationship="mother", receives_academic_updates=False,
        )
        scope = dict(school=self.school, teacher=self.teacher, subject=self.subject, term=self.term,
                     classroom=self.assigned_class)
        HomeworkAssignment.objects.create(
            **scope, title="Authorised lesson", assigned_on=timezone.localdate(),
            due_at=timezone.now() + datetime.timedelta(days=1), status="published",
        )
        TimetableEntry.objects.create(**scope, campus=self.campus, weekday=1, start_time="09:00", end_time="10:00")
        self.client.force_login(parent)
        detail = self.client.get(reverse("students:student_detail", args=[self.assigned_student.pk]))
        self.assertNotContains(detail, "Private Two")
        for enabled in [False, True]:
            link.receives_academic_updates = enabled
            link.save()
            self.assertEqual(len(self.client.get("/").context["parent_homework"]), int(enabled))
            homework = self.client.get(reverse("academics:homework_list"))
            self.assertEqual(homework.context["assignments"].count(), int(enabled))
            timetable = self.client.get(reverse("academics:timetable_list"))
            self.assertEqual(timetable.context["entry_count"], int(enabled))

    def test_student_sees_only_own_published_data_and_current_learning(self):
        user = User.objects.create_user("student", role="student", school=self.school)
        self.client.force_login(user)
        self.assertContains(self.client.get("/"), "Connect your learner record")
        self.assigned_student.user = user
        self.assigned_student.save()
        scope = dict(school=self.school, teacher=self.teacher, subject=self.subject, term=self.term)
        for classroom, label in [(self.assigned_class, "Assigned"), (self.other_class, "Hidden")]:
            HomeworkAssignment.objects.create(
                **scope, classroom=classroom, title=f"{label} homework", assigned_on=timezone.localdate(),
                due_at=timezone.now() + datetime.timedelta(days=1), status="published",
            )
        scope["classroom"] = self.assigned_class
        TimetableEntry.objects.create(
            **scope, campus=self.campus, weekday=1, start_time="09:00", end_time="10:00", room="Room 12",
        )
        HomeworkAssignment.objects.create(
            **scope, title="Draft homework", assigned_on=timezone.localdate(),
            due_at=timezone.now() + datetime.timedelta(days=1),
        )
        for status in ["draft", "published"]:
            test = Assessment.objects.create(
                **scope, title=f"{status} quiz", status=status, assessment_date=timezone.localdate(),
            )
            AssessmentScore.objects.create(student=self.assigned_student, assessment=test, score=0)
            AssessmentScore.objects.create(student=self.other_student, assessment=test, score=91, comment="Private mark")
        report = ReportCard.objects.create(
            student=self.assigned_student, school=self.school, classroom=self.assigned_class,
            term=self.term, teacher_comment="Personal report",
        )
        page = self.client.get("/")
        for visible in ["Assigned homework", "Room 12", "published quiz", "0 / 100"]:
            self.assertContains(page, visible)
        for hidden in ["Hidden homework", "Draft homework", "Private mark", "draft quiz", "Personal report"]:
            self.assertNotContains(page, hidden)
        report.status = "published"
        report.save()
        self.term.status = "closed"
        self.term.save()
        page = self.client.get("/")
        self.assertContains(page, "Personal report")
        self.assertNotContains(page, "Room 12")
        self.assertNotContains(page, "Assigned homework")
        user.school = School.objects.create(name="New School", code="NEW")
        user.save()
        self.assertNotContains(self.client.get("/"), "Personal report")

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
