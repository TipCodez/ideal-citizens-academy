import datetime
import re
from io import BytesIO

from PIL import Image
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import (
    AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, Subject, TeacherAssignment, Term, TimetableEntry,
)
from apps.accounts.models import User
from apps.assessments.models import Assessment, AssessmentScore, ReportCard, ReportSubjectResult
from apps.audit.models import AuditLog
from apps.attendance.models import AttendanceRecord, AttendanceSession
from apps.dashboard.models import DepartmentTask, ReadAlert, ScheduleItem
from apps.notifications.models import Notice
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

    def _login_student(self):
        self.user = User.objects.create_user("personal", role="student", school=self.school,
                                             password="Correct.2940", email="old@example.org")
        self.assigned_student.user = self.user
        self.assigned_student.save()
        self.client.force_login(self.user)
        self.personal = reverse("dashboard:personal")

    def test_pending_login_can_recover_without_exposing_a_record_or_signing_out(self):
        login = User.objects.create_user("ICA-001", first_name="Assigned", last_name="Learner",
                                         school=self.school, role="student")
        self.client.force_login(login)
        pages = ["personal", "results", "statement", "timetable", "homework", "attendance", "progress",
                 "exams", "calendar", "academics", "alerts", "more", "card", "requests"]
        for name in pages:
            with self.subTest(name=name):
                response = self.client.get(reverse("dashboard:" + name))
                self.assertContains(response, "Check access")
                self.assertNotContains(response, "Switch account")
                self.assertNotContains(response, reverse("audit:audit_list"))
                self.assertNotContains(response, self.assigned_student.index_number)
                self.assertNotContains(response, self.other_student.full_name)
                self.assertNotContains(response, 'href="/my/fees/"')
        self.assertContains(self.client.get("/my/security/"), "Change password")
        self.assertContains(self.client.get("/my/profile/"), "My Profile")
        for url in ("/my/photo/", "/my/card.pdf", "/my/statement.pdf"):
            self.assertEqual(self.client.get(url).status_code, 404)
        check = reverse("dashboard:check_access")
        self.assertEqual(self.client.get(check).status_code, 405)
        self.assigned_student.refresh_from_db()
        self.assertIsNone(self.assigned_student.user_id)
        self.assertRedirects(self.client.post(check), "/my/profile/")
        self.assigned_student.refresh_from_db()
        self.assertEqual(self.assigned_student.user_id, login.pk)
        for name in pages:
            with self.subTest(connected=name):
                response = self.client.get(reverse("dashboard:" + name))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["learner"], self.assigned_student)
                self.assertNotContains(response, self.other_student.full_name)

    def test_student_has_no_audit_history_and_signs_out_before_changing_accounts(self):
        self._login_student()
        audit_url = reverse("audit:audit_list")
        security = self.client.get(reverse("dashboard:security"))
        self.assertNotIn("history", security.context)
        self.assertNotContains(security, "Recent sign-ins and sign-outs")
        self.assertContains(security, "Sign out other devices")
        for page in [security, self.client.get("/"), self.client.get(reverse("dashboard:more"))]:
            self.assertNotContains(page, audit_url)
            self.assertNotContains(page, "Switch account")
            self.assertContains(page, reverse("accounts:logout"))
        self.assertEqual(self.client.get(audit_url).status_code, 403)
        login = reverse("accounts:login")
        self.assertRedirects(self.client.get(login), "/")
        self.assertRedirects(self.client.post(login, {
            "username": self.teacher.username, "password": "test-password",
        }), "/")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertRedirects(self.client.post(reverse("accounts:logout")), login)
        self.assertTrue(AuditLog.objects.filter(actor=self.user, action="logout").exists())
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(audit_url), "Audit Trail")

    def test_access_recheck_rejects_unsafe_matches_and_stale_form_writes(self):
        user = User.objects.create_user("ICA-001", first_name="Assigned", last_name="Learner",
                                        school=self.school, role="student")
        self.client.force_login(user)
        check = reverse("dashboard:check_access")
        for state in ({"portal_link_blocked": True}, {"portal_link_blocked": False, "status": "withdrawn"},
                      {"status": "active", "first_name": "Different"}, {"user": self.teacher}):
            Student.objects.filter(pk=self.assigned_student.pk).update(**state)
            response = self.client.post(check, {"student_id": self.other_student.pk}, follow=True)
            self.assertContains(response, "Check access")
            self.assertFalse(Student.objects.filter(user=user).exists())
        Student.objects.filter(pk=self.assigned_student.pk).update(user=user, portal_link_blocked=True)
        response = self.client.post("/my/profile/", {"action": "contact", "address": "Wrong"})
        self.assertContains(response, "Check access")
        self.assigned_student.refresh_from_db()
        self.assertNotEqual(self.assigned_student.address, "Wrong")
        self.assertContains(self.client.get(reverse("accounts:profile"), follow=True), "Check access")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(check).status_code, 404)

    def test_index_serial_is_per_year_and_immutable(self):
        self.assertEqual(self.assigned_student.index_number, "ICA000126")
        self.assertEqual(self.other_student.index_number, "ICA000226")
        learner = self.assigned_student
        learner.index_number = "EDITED"
        learner.admission_date = "2027-01-03"
        learner.save()
        learner.refresh_from_db()
        self.assertEqual(learner.index_number, "ICA000126")
        applicant = Student.objects.create(
            school=self.school, campus=self.campus, first_name="New", last_name="Learner",
            admission_number="NEW", date_of_birth="2016-01-01", gender="female",
            admission_date="2027-01-01", status="applicant",
        )
        self.assertIsNone(applicant.index_number)
        Enrollment.objects.create(student=applicant, academic_year=self.year, classroom=self.assigned_class,
                                  enrolled_on="2027-01-01")
        self.assertEqual(applicant.index_number, "ICA000127")
        applicant.status = "active"
        applicant.save(update_fields=["status"])
        self.assertEqual(applicant.index_number, "ICA000127")
        self.client.force_login(self.admin)
        listing = self.client.get(reverse("students:student_list"), {"q": "ICA000126"})
        self.assertContains(listing, learner.full_name)
        self.assertNotContains(listing, self.other_student.full_name)

    def test_profile_is_self_only_and_picture_is_private(self):
        self._login_student()
        page = self.client.get(self.personal)
        for item in ["ICA000126", "Basic 1", "1 January 2018", "old@example.org"]:
            self.assertContains(page, item)
        self.assertNotContains(page, self.other_student.full_name)
        bad = SimpleUploadedFile("file.jpg", b"not a photo")
        response = self.client.post(self.personal, {"action": "contact", "photo": bad})
        self.assertContains(response, "Select a valid")
        data = BytesIO()
        Image.new("RGB", (800, 600)).save(data, "PNG")
        response = self.client.post(self.personal, {
            "action": "contact", "phone": "0200000000", "address": "New home",
            "student_id": self.other_student.pk, "email": "not-verified@example.org",
            "date_of_birth": "2010-01-01", "photo": SimpleUploadedFile("photo.png", data.getvalue()),
        })
        self.assertEqual(response.status_code, 302)
        self.assigned_student.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(self.assigned_student.address, "New home")
        self.assertEqual(self.assigned_student.date_of_birth.year, 2018)
        self.assertEqual(self.user.email, "old@example.org")
        self.assertEqual(self.user.phone, "0200000000")
        picture = self.client.get(reverse("dashboard:photo"))
        self.assertEqual(picture["Content-Type"], "image/jpeg")
        self.assertEqual(Image.open(BytesIO(picture.content)).size, (512, 384))
        self.client.force_login(self.teacher)
        for page in ["personal", "photo", "statement", "results"]:
            self.assertEqual(self.client.get(reverse("dashboard:" + page)).status_code, 404)

    @override_settings(PUBLIC_BASE_URL="https://school.example.org")
    def test_student_email_requires_password_and_one_time_code(self):
        self._login_student()
        data = {"action": "email", "email": "new@example.org", "password": "wrong"}
        self.assertContains(self.client.post(self.personal, data), "Enter your current password")
        self.assertFalse(mail.outbox)
        data["password"] = "Correct.2940"
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.personal, data).status_code, 302)
        self.assertEqual(mail.outbox[0].to, ["new@example.org"])
        code = re.search(r"\d{6}", mail.outbox[0].body).group()
        self.assertContains(self.client.post(self.personal, data), "Wait one minute")
        wrong = "000000" if code != "000000" else "000001"
        self.assertContains(self.client.post(self.personal, {"action": "verify", "code": wrong}), "Incorrect code")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "old@example.org")
        response = self.client.post(self.personal, {"action": "verify", "code": code})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@example.org")
        self.assertFalse(self.user.emailchange.digest)

    def test_published_class_position_excludes_other_classes_and_waits_for_all(self):
        self._login_student()
        peer = self._student("ICA-003", "Another", "Learner", self.assigned_class)
        third = self._student("ICA-004", "One", "More", self.assigned_class)
        for learner, score in [(self.assigned_student, 75), (peer, 75), (third, 84), (self.other_student, 91)]:
            report = ReportCard.objects.create(
                student=learner, term=self.term, school=self.school, classroom=learner.current_enrollment.classroom,
                status="draft" if learner == peer else "published",
            )
            ReportSubjectResult.objects.create(report_card=report, subject=self.subject,
                                                average_percentage=score, grade="B")
        url = reverse("dashboard:results")
        self.assertContains(self.client.get(url), "Pending")
        ReportCard.objects.filter(student=peer).update(status="published")
        page = self.client.get(url)
        self.assertContains(page, "2 of 3")
        self.assertContains(page, "75.00% B")
        self.assertNotContains(page, "84.00%")
        self.assertNotContains(page, "91.00%")
        ReportCard.objects.filter(student=peer).update(status="draft")
        self.assertNotContains(self.client.get(url), "2 of 3")

    def _today_term(self):
        self.today = timezone.localdate()
        self.term.start_date = self.today - datetime.timedelta(days=20)
        self.term.end_date = self.today + datetime.timedelta(days=30)
        self.term.save()
        Enrollment.objects.update(enrolled_on=self.term.start_date)

    def _pdf(self, name, *args):
        result = self.client.get(reverse("dashboard:" + name, args=args))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result["Content-Type"], "application/pdf")
        self.assertIn("attachment", result["Content-Disposition"])
        self.assertTrue(b"".join(result.streaming_content).startswith(b"%PDF"))

    def test_exam_publication_withdrawal_and_calendar_isolation(self):
        self._today_term()
        self._login_student()
        url = reverse("dashboard:schedule")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        tomorrow = self.today + datetime.timedelta(days=1)
        peer = self._student("P-20", "Peer", "Student", self.assigned_class)
        data = {"school": self.school.pk, "term": self.term.pk, "kind": "exam",
                "title": "Practical assessment", "subject": self.subject.pk, "classroom": self.assigned_class.pk,
                "starts": f"{tomorrow}T09:00", "ends": f"{tomorrow}T10:00", "venue": "West hall",
                "seating": f"{self.assigned_student.index_number}, A16\n{peer.index_number}, PrivateSeat"}
        self.assertContains(self.client.post(url, {**data, "seating": f"{self.other_student.index_number}, X2"}),
                            "not enrolled in this class")
        self.assertContains(self.client.post(url, {**data, "venue": ""}), "Exams require")
        self.assertRedirects(self.client.post(url, data), url)
        item = ScheduleItem.objects.get()
        release = reverse("dashboard:release", args=[item.pk])
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("dashboard:exams")), item.title)
        self.assertEqual(self.client.post(release).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(release, {"revision": item.updated_at.isoformat(), "action": "publish"})
        self.assertContains(self.client.post(url, data), "already has a published exam")
        item.refresh_from_db()
        self.assertIsNotNone(item.published_at)
        self.client.force_login(self.user)
        for name in ("calendar", "exams", "alerts", "home"):
            self.assertContains(self.client.get(reverse("dashboard:" + name)), item.title)
        self._pdf("exams_pdf")
        self.assertContains(self.client.get(reverse("dashboard:exams")), "A16")
        self.assertNotContains(self.client.get(reverse("dashboard:exams")), "PrivateSeat")
        self.client.force_login(self.admin)
        self.client.post(release, {"revision": item.updated_at.isoformat(), "action": "withdraw"})
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("dashboard:alerts")), item.title)
        self.assertEqual(self.client.get(reverse("dashboard:exams_pdf")).status_code, 404)

    def test_study_pages_attendance_history_and_alerts(self):
        self._today_term()
        self._login_student()
        for days, status, mark in [(1, "submitted", "late"), (2, "locked", "absent"),
                                   (3, "submitted", "excused"), (4, "draft", "present")]:
            session = AttendanceSession.objects.create(
                school=self.school, campus=self.campus, term=self.term, classroom=self.assigned_class,
                date=self.today - datetime.timedelta(days=days), status=status,
            )
            AttendanceRecord.objects.create(session=session, student=self.assigned_student,
                                            status=mark, arrival_time="08:37", note="Private staff note")
        page = self.client.get(reverse("dashboard:attendance"), {"term": self.term.pk})
        self.assertContains(page, "50.0%")
        self.assertContains(page, "08:37")
        self.assertNotContains(page, "Private staff note")
        self.assertNotContains(page, "<strong>Present</strong>")
        scope = dict(school=self.school, subject=self.subject, teacher=self.teacher, term=self.term)
        for classroom, label in [(self.assigned_class, "Archived homework"), (self.other_class, "Different homework")]:
            HomeworkAssignment.objects.create(
                **scope, classroom=classroom, title=label, assigned_on=self.term.start_date,
                due_at=timezone.now() - datetime.timedelta(days=1), status="closed",
            )
        page = self.client.get(reverse("dashboard:homework"))
        self.assertContains(page, "Archived homework")
        self.assertNotContains(page, "Different homework")
        TimetableEntry.objects.create(**scope, classroom=self.assigned_class, campus=self.campus, weekday=2,
                                      start_time="09:00", end_time="10:00", room="North hall")
        self.assertContains(self.client.get(reverse("dashboard:timetable")), "North hall")
        self._pdf("timetable_pdf")
        for audience in ["students", "guardians"]:
            Notice.objects.create(school=self.school, title=audience + " notice", audience=audience,
                                  body="Details", published_at=timezone.now())
        alerts = reverse("dashboard:alerts")
        page = self.client.get(alerts)
        self.assertContains(page, "students notice")
        self.assertNotContains(page, "guardians notice")
        self.assertNotContains(page, "Different homework")
        self.client.post(alerts, {"key": "fake"})
        self.assertFalse(ReadAlert.objects.exists())
        self.client.post(alerts, {"key": "all"})
        self.assertEqual(self.client.get(alerts).context["unread"], 0)
        self.assertTrue(ReadAlert.objects.filter(student=self.assigned_student).exists())
        for section in ["academics", "more", "progress", "calendar", "results"]:
            self.assertEqual(self.client.get(reverse("dashboard:" + section)).status_code, 200)
        self.client.force_login(self.teacher)
        for section in ["alerts", "calendar", "progress", "homework", "attendance", "academics", "exams"]:
            self.assertEqual(self.client.get(reverse("dashboard:" + section)).status_code, 404)

    def test_progress_history_and_download_only_published_own_report(self):
        self._login_student()
        previous = Term.objects.create(academic_year=self.year, name="Earlier", sequence=2, status="closed",
                                       start_date="2026-03-01", end_date="2026-07-01")
        for student, term, average in [(self.assigned_student, previous, 60), (self.assigned_student, self.term, 75),
                                       (self.other_student, self.term, 90)]:
            report = ReportCard.objects.create(school=self.school, student=student, term=term,
                                                classroom=student.current_enrollment.classroom, status="published",
                                                published_at=timezone.now())
            ReportSubjectResult.objects.create(report_card=report, subject=self.subject, average_percentage=average)
        page = self.client.get(reverse("dashboard:progress"))
        self.assertContains(page, "+15.00 points")
        self.assertNotContains(page, "90.00%")
        self.assertEqual(self.client.get(reverse("dashboard:report_pdf", args=[report.pk])).status_code, 404)
        own = ReportCard.objects.get(student=self.assigned_student, term=self.term)
        self._pdf("report_pdf", own.pk)
        own.status = "draft"
        own.save()
        self.assertEqual(self.client.get(reverse("dashboard:report_pdf", args=[own.pk])).status_code, 404)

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
