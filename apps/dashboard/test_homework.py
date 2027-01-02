from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.academics.models import (
    AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, HomeworkAttempt, Subject, TeacherAssignment, Term,
)
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student
from .models import StudentPreferences


class SubmissionTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        dates = dict(start_date=today - timedelta(days=30), end_date=today + timedelta(days=30), status="active")
        self.school = School.objects.create(name="Academy", code="ICA")
        campus = Campus.objects.create(school=self.school, name="Main", code="M")
        year = AcademicYear.objects.create(school=self.school, name="Current", **dates)
        self.term = Term.objects.create(academic_year=year, name="First", **dates)
        level = EducationLevel.objects.create(school=self.school, name="Primary", order=1)
        classroom = ClassRoom.objects.create(school=self.school, campus=campus, name="Primary 1", level=level)
        subject = Subject.objects.create(school=self.school, name="Maths", code="MA")
        self.teacher = User.objects.create_user("teacher", role="teacher", school=self.school)
        scope = dict(school=self.school, classroom=classroom, subject=subject, teacher=self.teacher)
        self.assignment = TeacherAssignment.objects.create(academic_year=year, **scope)
        self.task = HomeworkAssignment.objects.create(
            term=self.term, title="Fractions", instructions="Show working", status="published",
            assigned_on=today - timedelta(days=3), due_at=timezone.now() + timedelta(hours=6),
            online_submission=True, **scope,
        )
        for n in range(2):
            user = User.objects.create_user(f"user{n}", role="student", school=self.school)
            pupil = Student.objects.create(
                user=user, school=self.school, campus=campus, admission_number=f"A{n}",
                first_name="Child", last_name=str(n), date_of_birth="2017-05-01", admission_date=today,
                gender="female",
            )
            Enrollment.objects.create(student=pupil, classroom=classroom, academic_year=year,
                                      enrolled_on=today - timedelta(days=5))
        self.student = pupil
        self.peer = User.objects.get(username="user0")
        self.client.force_login(pupil.user)
        self.work = reverse("dashboard:homework_work", args=[self.task.pk])
        self.queue = reverse("academics:submissions", args=[self.task.pk])
        self.review = reverse("academics:review", args=[self.task.pk, pupil.pk])
        self.alerts = reverse("dashboard:alerts")

    def send(self, action="submit", **extra):
        current = self.task.attempts.first()
        revision = current.updated_at.isoformat() if current else "new"
        return self.client.post(self.work, {"action": action, "answer": "One half", "revision": revision, **extra})

    def test_submission_review_and_revision_after_deadline(self):
        self.assertContains(self.client.get(reverse("dashboard:homework")), self.work)
        self.assertContains(self.client.get(self.alerts), "Due soon: Fractions")
        self.assertContains(self.client.get("/"), self.work)
        self.assertRedirects(self.send(student_id=self.peer.student_profile.pk), self.work)
        first = HomeworkAttempt.objects.get()
        self.assertEqual(first.student, self.student)
        self.assertContains(self.client.get(self.work), f"Receipt #{first.pk}")
        self.assertNotContains(self.client.get(self.alerts), "Due soon: Fractions")
        self.assertFalse(self.client.get("/").context["homework"])
        self.assertEqual(self.send(answer="overwrite").status_code, 403)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("academics:homework_detail", args=[self.task.pk])), self.queue)
        queue = self.client.get(self.queue, {"filter": "submitted"})
        self.assertContains(queue, self.review)
        self.assertNotContains(queue, self.peer.student_profile.index_number)
        self.assertContains(self.client.get(self.review), "One half")
        self.task.due_at = timezone.now() - timedelta(hours=3)
        self.task.save()
        response = self.client.post(self.review, {"attempt": first.pk, "action": "returned", "feedback": "Show steps"})
        self.assertRedirects(response, self.queue)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get("/"), "Revision requested")
        todo = self.client.get(reverse("dashboard:homework"))
        self.assertContains(todo, "Open for revision")
        self.assertEqual([item.pk for item in todo.context["upcoming"]], [self.task.pk])
        alerts = self.client.get(self.alerts)
        key = next(row["key"] for row in alerts.context["page"] if row["key"].startswith("feedback:"))
        self.assertRedirects(self.client.post(self.alerts, {"key": key}), self.work)
        self.assertContains(self.client.get(self.work), "Show steps")
        self.send("save", answer="Revising privately")
        self.client.force_login(self.teacher)
        self.assertNotContains(self.client.get(self.review), "Revising privately")
        self.client.force_login(self.student.user)
        self.assertRedirects(self.send(answer="1 divided by 2"), self.work)
        second = self.task.attempts.first()
        self.assertEqual(second.number, 2)
        self.client.force_login(self.teacher)
        self.client.post(self.review, {"attempt": first.pk, "action": "reviewed", "feedback": "Stale"})
        second.refresh_from_db()
        self.assertEqual(second.status, "submitted")
        self.client.post(self.review, {"attempt": second.pk, "action": "reviewed", "feedback": "Correct"})
        self.client.force_login(self.student.user)
        page = self.client.get(self.work)
        for text in ["Correct", "Show steps", "One half", "1 divided by 2"]:
            self.assertContains(page, text)
        self.assertNotContains(page, "Submit homework")
        StudentPreferences.objects.create(account=self.student.user, show_learning=False)
        self.assertNotContains(self.client.get(self.alerts), "Reviewed: Fractions")

    def test_photo_and_draft_are_private_and_access_is_rechecked(self):
        buf = BytesIO()
        Image.new("RGB", (450, 650), "white").save(buf, format="PNG")
        self.assertRedirects(self.send("save", photo=SimpleUploadedFile("page.png", buf.getvalue())), self.work)
        draft = HomeworkAttempt.objects.get()
        url = reverse("dashboard:homework_photo", args=[self.task.pk, draft.pk])
        self.assertEqual(self.client.get(url)["Content-Type"], "image/jpeg")
        self.assertEqual(self.client.get(self.queue).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.review).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertContains(self.client.get(self.queue), "Not submitted", count=3)
        self.client.force_login(self.student.user)
        self.assertRedirects(self.send(revision="new", answer="Old version"), self.work)
        draft.refresh_from_db()
        self.assertEqual(draft.answer, "One half")
        self.assertEqual(draft.status, "draft")
        self.assertRedirects(self.send(answer=""), self.work)
        self.assertEqual(HomeworkAttempt.objects.count(), 1)
        self.client.force_login(self.peer)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(self.work), "Receipt #")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.review), url)
        self.assertIn("no-store", self.client.get(url)["Cache-Control"])
        for school in (self.school, School.objects.create(code="OTH", name="Other")):
            self.client.force_login(User.objects.create_user(f"teacher{school.pk}", role="teacher", school=school))
            for path in [self.review, self.queue, url]:
                self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_login(self.teacher)
        self.assignment.is_active = False
        self.assignment.save()
        for path in [self.review, self.queue, url]:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_login(self.student.user)
        self.student.enrollments.update(status="transferred")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.work).status_code, 404)

    def test_offline_unpublished_closed_and_invalid_submissions(self):
        self.assertContains(self.send(answer=" "), "Type an answer")
        invalid = SimpleUploadedFile("bad.png", b"invalid")
        self.assertContains(self.send(photo=invalid), "Select a valid")
        self.task.online_submission = False
        self.task.save()
        self.assertNotContains(self.client.get(reverse("dashboard:homework")), self.work)
        self.assertEqual(self.send().status_code, 404)
        self.task.online_submission = True
        self.task.status = "draft"
        self.task.save()
        self.assertEqual(self.send().status_code, 404)
        self.task.status = "published"
        self.task.due_at = timezone.now() - timedelta(minutes=5)
        self.task.save()
        self.assertEqual(self.send().status_code, 403)
        self.task.due_at = timezone.now() + timedelta(hours=1)
        self.task.save()
        self.term.status = "closed"
        self.term.save()
        self.assertEqual(self.send().status_code, 403)
        self.assertFalse(HomeworkAttempt.objects.exists())

    def test_closure_allows_final_feedback_only(self):
        self.send()
        self.client.force_login(self.teacher)
        self.client.post(reverse("academics:homework_close", args=[self.task.pk]))
        attempt = HomeworkAttempt.objects.get()
        data = {"attempt": attempt.pk, "action": "returned", "feedback": "Try again"}
        self.assertEqual(self.client.post(self.review, data).status_code, 403)
        self.assertRedirects(self.client.post(self.review, {**data, "action": "reviewed"}), self.queue)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(self.work), "Try again")
        self.assertEqual(self.send().status_code, 403)
