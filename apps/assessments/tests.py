import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import (
    AcademicYear,
    ClassRoom,
    EducationLevel,
    GradeBoundary,
    GradeScale,
    Subject,
    TeacherAssignment,
    Term,
)
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Guardian, Student, StudentGuardian

from .models import Assessment, AssessmentScore


class AssessmentWorkflowTests(TestCase):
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
            school=self.school, campus=self.campus, level=self.level, name="Basic 4A"
        )
        self.subject = Subject.objects.create(school=self.school, name="Mathematics", code="MATH")
        self.subject.levels.add(self.level)
        self.teacher = User.objects.create_user(
            username="math-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.other_teacher = User.objects.create_user(
            username="other-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.officer = User.objects.create_user(
            username="academic-officer", password="test-password", role="academic_officer", school=self.school, campus=self.campus
        )
        TeacherAssignment.objects.create(
            school=self.school,
            academic_year=self.year,
            classroom=self.classroom,
            subject=self.subject,
            teacher=self.teacher,
        )
        self.student = Student.objects.create(
            school=self.school,
            campus=self.campus,
            admission_number="ICA-001",
            first_name="Ama",
            last_name="Mensah",
            date_of_birth=datetime.date(2016, 5, 2),
            gender="female",
            admission_date=datetime.date(2026, 8, 1),
        )
        self.second_student = Student.objects.create(
            school=self.school,
            campus=self.campus,
            admission_number="ICA-002",
            first_name="Kojo",
            last_name="Asare",
            date_of_birth=datetime.date(2016, 7, 8),
            gender="male",
            admission_date=datetime.date(2026, 8, 1),
        )
        for number, student in enumerate([self.student, self.second_student], start=1):
            Enrollment.objects.create(
                student=student,
                academic_year=self.year,
                classroom=self.classroom,
                enrolled_on=datetime.date(2026, 8, 1),
                roll_number=str(number),
            )
        self.parent_user = User.objects.create_user(
            username="ama-parent", password="test-password", role="parent", school=self.school, campus=self.campus
        )
        self.guardian = Guardian.objects.create(
            school=self.school, first_name="Esi", last_name="Mensah", phone="0200000000", user=self.parent_user
        )
        StudentGuardian.objects.create(
            student=self.student,
            guardian=self.guardian,
            relationship="mother",
            receives_academic_updates=True,
        )
        self.scale = GradeScale.objects.create(school=self.school, name="Standard", is_default=True)
        GradeBoundary.objects.create(grade_scale=self.scale, grade="A", min_score=80, max_score=100, remark="Excellent")
        GradeBoundary.objects.create(grade_scale=self.scale, grade="B", min_score=60, max_score=79, remark="Good")
        GradeBoundary.objects.create(grade_scale=self.scale, grade="F", min_score=0, max_score=59, remark="Needs support")

    def assessment_data(self):
        return {
            "school": self.school.pk,
            "term": self.term.pk,
            "classroom": self.classroom.pk,
            "subject": self.subject.pk,
            "teacher": self.teacher.pk,
            "grade_scale": self.scale.pk,
            "title": "Fractions quiz",
            "kind": "quiz",
            "assessment_date": "2026-08-10",
            "max_score": "20.00",
            "instructions": "Answer every question.",
        }

    def make_assessment(self, **overrides):
        values = {
            "school": self.school,
            "term": self.term,
            "classroom": self.classroom,
            "subject": self.subject,
            "teacher": self.teacher,
            "grade_scale": self.scale,
            "title": "Fractions quiz",
            "kind": "quiz",
            "assessment_date": datetime.date(2026, 8, 10),
            "max_score": Decimal("20.00"),
        }
        values.update(overrides)
        return Assessment.objects.create(**values)

    def test_assessment_rejects_unassigned_teacher(self):
        assessment = self.make_assessment(teacher=self.other_teacher, title="Invalid teacher")
        with self.assertRaisesMessage(ValidationError, "not assigned"):
            assessment.full_clean()

    def test_score_rejects_values_above_maximum(self):
        assessment = self.make_assessment()
        item = AssessmentScore(assessment=assessment, student=self.student, score=Decimal("20.01"))
        with self.assertRaisesMessage(ValidationError, "between 0 and"):
            item.full_clean()

    def test_teacher_creation_generates_score_rows(self):
        self.client.force_login(self.teacher)
        response = self.client.post(reverse("assessments:assessment_create"), self.assessment_data())
        self.assertEqual(response.status_code, 302)
        assessment = Assessment.objects.get()
        self.assertEqual(assessment.teacher, self.teacher)
        self.assertEqual(assessment.scores.count(), 2)
        self.assertRedirects(response, reverse("assessments:score_entry", args=[assessment.pk]))

    def test_scores_must_be_complete_before_publication(self):
        assessment = self.make_assessment()
        first = AssessmentScore.objects.create(assessment=assessment, student=self.student, score=Decimal("16"))
        second = AssessmentScore.objects.create(assessment=assessment, student=self.second_student)
        self.client.force_login(self.teacher)

        response = self.client.post(reverse("assessments:assessment_publish", args=[assessment.pk]), follow=True)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.DRAFT)
        self.assertContains(response, "Enter a score or mark every learner absent")

        response = self.client.post(reverse("assessments:score_entry", args=[assessment.pk]), {
            f"score_{first.pk}": "16",
            f"comment_{first.pk}": "Strong work",
            f"score_{second.pk}": "",
            f"absent_{second.pk}": "on",
            f"comment_{second.pk}": "Medical absence",
        })
        self.assertEqual(response.status_code, 302)
        self.client.post(reverse("assessments:assessment_publish", args=[assessment.pk]))
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.PUBLISHED)
        self.assertEqual(assessment.published_by, self.teacher)

    def test_grade_is_calculated_from_percentage(self):
        assessment = self.make_assessment()
        result = AssessmentScore.objects.create(assessment=assessment, student=self.student, score=Decimal("16"))
        self.assertEqual(result.percentage, Decimal("80.00"))
        self.assertEqual(result.grade, "A")
        self.assertEqual(result.grade_remark, "Excellent")
        below_boundary = AssessmentScore.objects.create(
            assessment=assessment, student=self.second_student, score=Decimal("15.99")
        )
        self.assertEqual(below_boundary.percentage, Decimal("79.95"))
        self.assertEqual(below_boundary.grade, "B")

    def test_parent_only_sees_linked_published_result(self):
        published = self.make_assessment(status=Assessment.Status.PUBLISHED)
        AssessmentScore.objects.create(assessment=published, student=self.student, score=Decimal("16"))
        AssessmentScore.objects.create(assessment=published, student=self.second_student, score=Decimal("18"))
        draft = self.make_assessment(title="Hidden draft")
        AssessmentScore.objects.create(assessment=draft, student=self.student, score=Decimal("15"))

        self.client.force_login(self.parent_user)
        response = self.client.get(reverse("assessments:assessment_list"))
        self.assertContains(response, published.title)
        self.assertNotContains(response, draft.title)
        detail = self.client.get(reverse("assessments:assessment_detail", args=[published.pk]))
        self.assertContains(detail, self.student.full_name)
        self.assertNotContains(detail, self.second_student.full_name)
        self.assertEqual(self.client.get(reverse("assessments:assessment_detail", args=[draft.pk])).status_code, 404)

    def test_teacher_cannot_manage_another_teachers_assessment(self):
        assessment = self.make_assessment(teacher=self.other_teacher)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("assessments:score_entry", args=[assessment.pk])).status_code, 404)

    def test_academic_leadership_can_reopen_results(self):
        assessment = self.make_assessment(status=Assessment.Status.PUBLISHED)
        self.client.force_login(self.officer)
        response = self.client.post(reverse("assessments:assessment_reopen", args=[assessment.pk]))
        self.assertEqual(response.status_code, 302)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.DRAFT)
        self.assertIsNone(assessment.published_at)
