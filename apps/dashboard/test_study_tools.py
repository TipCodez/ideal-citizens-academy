from datetime import timedelta
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Subject, TeacherAssignment, Term
from apps.accounts.models import User
from apps.assessments.models import ReportCard, ReportSubjectResult
from apps.departments.models import Book, Loan
from apps.finance.models import Invoice, InvoiceLine
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Student

from . import learning
from .models import Clearance, LearningResource, StudentPreferences, StudyPlan


def url(name, *args):
    return reverse("dashboard:" + name, args=args)


class StudyToolsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        today = timezone.localdate()
        dates = dict(start_date=today - timedelta(days=30), end_date=today + timedelta(days=30), status="active")
        cls.school = School.objects.create(name="Academy", code="ICA")
        campus = Campus.objects.create(school=cls.school, name="Main", code="M")
        cls.year = AcademicYear.objects.create(school=cls.school, name="2026/27", **dates)
        cls.term = Term.objects.create(academic_year=cls.year, name="First", **dates)
        level = EducationLevel.objects.create(school=cls.school, name="Primary", order=1)
        cls.room = ClassRoom.objects.create(school=cls.school, campus=campus, name="Primary 1", level=level)
        cls.subject = Subject.objects.create(school=cls.school, name="Maths", code="MA")
        cls.teacher = User.objects.create_user("teacher", role="teacher", school=cls.school)
        cls.head = User.objects.create_user("head", role="headteacher", school=cls.school)
        cls.assignment = TeacherAssignment.objects.create(
            school=cls.school, classroom=cls.room, subject=cls.subject, teacher=cls.teacher, academic_year=cls.year,
        )
        cls.children = []
        for n in range(2):
            user = User.objects.create_user(f"user{n}", role="student", school=cls.school)
            pupil = Student.objects.create(
                user=user, school=cls.school, campus=campus, admission_number=f"A{n}",
                first_name="Child", last_name=str(n), date_of_birth="2017-05-01", admission_date=today,
                gender="female",
            )
            Enrollment.objects.create(student=pupil, classroom=cls.room, academic_year=cls.year,
                                      enrolled_on=today - timedelta(days=5))
            cls.children.append(pupil)
        cls.student, cls.peer = cls.children

    def setUp(self):
        self.client.force_login(self.student.user)
        self.payload = dict(assignment=self.assignment.pk, term=self.term.pk, kind="revision",
                            title="Equivalent fractions", body="What is half of six?", solution="Three")

    def test_publish_download_withdraw(self):
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(url("resource_new")), "Maths")
        self.assertEqual(self.client.post(url("resource_new"), self.payload).status_code, 302)
        item = LearningResource.objects.get()
        download = url("resource_download", item.pk)
        release = url("resource_release", item.pk)
        detail = url("resource_detail", item.pk)
        self.assertContains(self.client.get(detail), "Draft preview")
        self.assertContains(self.client.get(url("resource_edit", item.pk)), "Equivalent fractions")
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(download).status_code, 404)
        self.assertEqual(self.client.post(release).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(release).status_code, 405)
        self.client.post(release, {"action": "publish", "revision": item.updated_at.isoformat()})
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(url("resources"), {"subject": self.subject.pk}), item.title)
        self.assertNotContains(self.client.get(url("resources"), {"kind": "paper"}), item.title)
        self.assertContains(self.client.get(detail), "Check your answers")
        self.assertContains(self.client.get(download), "Three")
        alert = next(a for a in learning.inbox(self.student) if a["route"] == "dashboard:resource_detail")
        self.assertRedirects(self.client.post(url("alerts"), {"key": alert["key"]}), detail)
        self.client.force_login(self.teacher)
        self.client.post(release, {"action": "withdraw", "revision": item.updated_at.isoformat()})
        item.refresh_from_db()
        self.assertIsNotNone(item.published_at)
        self.client.post(release, {"action": "withdraw", "revision": item.updated_at.isoformat()})
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(download).status_code, 404)
        self.assertNotIn(alert["key"], [a["key"] for a in learning.inbox(self.student)])

    def test_upload_and_scope(self):
        self.client.force_login(self.teacher)
        self.client.post(url("resource_new"), dict(self.payload, upload=SimpleUploadedFile("x.pdf", b"<html>")))
        self.client.post(url("resource_new"), dict(self.payload, assignment=999))
        self.assertFalse(LearningResource.objects.exists())
        data = b"%PDF-1.4\nexample\n%%EOF"
        self.client.post(url("resource_new"), dict(self.payload, body="", upload=SimpleUploadedFile("x.pdf", data)))
        item = LearningResource.objects.get()
        item.published_at = timezone.now()
        item.save()
        download = url("resource_download", item.pk)
        self.assignment.is_active = False
        self.assignment.save()
        self.assertEqual(self.client.get(download).status_code, 404)
        self.client.force_login(self.student.user)
        response = self.client.get(download)
        self.assertEqual(response.content, data)
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.student.enrollments.update(status="withdrawn")
        self.assertEqual(self.client.get(download).status_code, 404)

    def test_other_class_year_and_school_are_not_visible(self):
        other = ClassRoom.objects.create(school=self.school, campus=self.student.campus,
                                         name="Primary 2", level=self.room.level)
        other_year = AcademicYear.objects.create(school=self.school, name="Next",
                                                 start_date=self.year.end_date, end_date=self.year.end_date)
        term = Term.objects.create(academic_year=other_year, name="Next", start_date=self.year.end_date,
                                   end_date=self.year.end_date)
        elsewhere = School.objects.create(name="Elsewhere", code="ELS")
        for school, room, period in [(elsewhere, self.room, self.term), (self.school, other, self.term),
                                     (self.school, self.room, term)]:
            item = LearningResource.objects.create(school=school, subject=self.subject, classroom=room, term=period,
                                                   title="Private lesson", kind="notes", body="Private",
                                                   published_at=timezone.now(), created_by=self.teacher)
            self.assertEqual(self.client.get(url("resource_download", item.pk)).status_code, 404)
        self.assertNotContains(self.client.get(url("resources")), "Private lesson")
        self.assertNotContains(self.client.get(url("alerts")), "Private lesson")
        other_head = User.objects.create_user("other", role="headteacher", school=elsewhere)
        self.client.force_login(other_head)
        self.assertEqual(self.client.get(url("review_clearance", self.student.pk)).status_code, 404)

    def test_planner_private_and_due(self):
        starts = timezone.localtime() + timedelta(minutes=30)
        data = dict(title="Revise fractions", starts=starts.strftime("%Y-%m-%dT%H:%M"), minutes=15)
        self.assertRedirects(self.client.post(url("planner"), data), url("planner"))
        plan = StudyPlan.objects.get()
        edit = url("plan_edit", plan.pk)
        self.assertContains(self.client.get(url("calendar")), plan.title)
        self.assertNotContains(self.client.get(url("alerts")), plan.title)
        self.client.post(edit, dict(data, revision=plan.updated_at.isoformat(), minutes=60))
        self.assertContains(self.client.get(url("alerts")), plan.title)
        StudentPreferences.objects.update_or_create(account=self.student.user, defaults={"show_learning": False})
        self.assertNotContains(self.client.get(url("alerts")), plan.title)
        plan.refresh_from_db()
        done = dict(action="done", revision=plan.updated_at.isoformat())
        self.client.force_login(self.peer.user)
        self.assertEqual(self.client.post(edit, done).status_code, 404)
        self.assertNotContains(self.client.get(url("calendar")), plan.title)
        self.client.force_login(self.student.user)
        self.client.post(edit, done)
        self.assertNotContains(self.client.get(url("calendar")), plan.title)
        self.assertContains(self.client.get(url("planner")), "Reopen")

    def test_clearance_requires_leadership_and_live_checks(self):
        review = url("review_clearance", self.student.pk)
        data = dict(status="cleared", enrollment=self.student.enrollments.get().pk, revision="new")
        self.assertEqual(self.client.post(review, data).status_code, 404)
        self.assertEqual(self.client.post(url("clearance"), data).status_code, 404)
        self.client.force_login(self.head)
        today = timezone.localdate()
        invoice = Invoice.objects.create(school=self.school, invoice_number="INV", term=self.term, classroom=self.room,
                                         student=self.student, issued_on=today, due_date=today)
        InvoiceLine.objects.create(invoice=invoice, description="Fees", amount=25)
        self.assertContains(self.client.post(review + "?term=999", data), "Resolve the outstanding")
        self.assertFalse(Clearance.objects.exists())
        invoice.status = "void"
        invoice.save()
        self.assertRedirects(self.client.post(review, data), review)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(url("clearance")), "Cleared")
        book = Book.objects.create(school=self.school, title="Learning", accession="B1", author="A")
        Loan.objects.create(book=book, borrower=self.student, school=self.school, due_on=today)
        self.assertContains(self.client.get(url("clearance")), "Action needed")
        self.client.force_login(self.peer.user)
        self.assertContains(self.client.get(url("clearance")), "Pending review")

    def report(self, term, student, status="published"):
        card = ReportCard.objects.create(student=student, school=self.school, classroom=self.room, term=term,
                                         status=status, published_at=timezone.now())
        ReportSubjectResult.objects.create(report_card=card, subject=self.subject, grade="A", average_percentage=82)
        return card

    def test_transcript_uses_only_own_published_reports(self):
        self.report(self.term, self.peer)
        card = self.report(self.term, self.student, "draft")
        self.assertEqual(self.client.get(url("transcript_pdf")).status_code, 404)
        card.status = "published"
        card.save()
        with patch("apps.dashboard.documents.pdf") as pdf:
            from django.http import HttpResponse
            pdf.return_value = HttpResponse()
            self.client.get(url("transcript_pdf"))
            groups = pdf.call_args.args[-1]
            self.assertEqual(len(groups), 1)
            self.assertIn("82.00%", str(groups))
        response = self.client.get(url("transcript_pdf"))
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        self.assertContains(self.client.get(url("progress")), "1 of 2")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url("transcript_pdf")).status_code, 404)

    def test_subject_trends_and_batched_positions(self):
        from .study import progress
        for student in self.children:
            self.report(self.term, student)
        with CaptureQueriesContext(connection) as first:
            progress(self.student)
        second = Term.objects.create(name="Second", sequence=2, academic_year=self.year,
                                     start_date=self.term.end_date, end_date=self.term.end_date + timedelta(days=50))
        self.report(second, self.student)
        with CaptureQueriesContext(connection) as both:
            result = progress(self.student, str(self.subject.pk))
        self.assertEqual(len(first), len(both))
        self.assertEqual([card.position for card in result["cards"]], [None, "1 of 2"])
        self.assertEqual(len(result["history"]), 2)
        self.assertContains(self.client.get(url("progress"), {"subject": self.subject.pk}), "Maths: ")

    def test_library_query_count_and_binary_exclusion(self):
        def add_item():
            LearningResource.objects.create(
                school=self.school, subject=self.subject, classroom=self.room, term=self.term, title="Algebra",
                body="Read me", kind="notes", published_at=timezone.now(), created_by=self.teacher,
            )
        add_item()
        self.client.get(url("resources"))
        with CaptureQueriesContext(connection) as one:
            self.client.get(url("resources"))
        for _ in range(14):
            add_item()
        with CaptureQueriesContext(connection) as many:
            response = self.client.get(url("resources"))
        self.assertContains(response, "Next")
        self.assertEqual(len(one), len(many))
        self.assertFalse(any('"attachment"' in q["sql"] for q in many))
