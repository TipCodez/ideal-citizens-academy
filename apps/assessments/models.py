from decimal import Decimal, ROUND_FLOOR

from django.core.exceptions import ValidationError
from django.db import models

from apps.academics.models import TeacherAssignment
from apps.organisations.models import TimeStampedModel


class Assessment(TimeStampedModel):
    class Kind(models.TextChoices):
        CLASSWORK = "classwork", "Classwork"
        QUIZ = "quiz", "Quiz"
        PROJECT = "project", "Project"
        MIDTERM = "midterm", "Mid-term examination"
        EXAM = "exam", "End-of-term examination"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="assessments")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="assessments")
    classroom = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT, related_name="assessments")
    subject = models.ForeignKey("academics.Subject", on_delete=models.PROTECT, related_name="assessments")
    teacher = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="assessments")
    grade_scale = models.ForeignKey(
        "academics.GradeScale", on_delete=models.PROTECT, related_name="assessments", null=True, blank=True
    )
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.CLASSWORK)
    assessment_date = models.DateField()
    max_score = models.DecimalField(max_digits=6, decimal_places=2, default=100)
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    published_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="published_assessments"
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-assessment_date", "classroom__name", "subject__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["term", "classroom", "subject", "title"], name="unique_assessment_title_per_subject"
            )
        ]
        indexes = [
            models.Index(fields=["school", "term", "status"]),
            models.Index(fields=["classroom", "subject", "assessment_date"]),
        ]

    def __str__(self):
        return f"{self.title} - {self.subject.name} / {self.classroom.name}"

    def clean(self):
        errors = {}
        related = [
            ("term", self.term_id and self.term.academic_year.school_id),
            ("classroom", self.classroom_id and self.classroom.school_id),
            ("subject", self.subject_id and self.subject.school_id),
            ("teacher", self.teacher_id and self.teacher.school_id),
            ("grade_scale", self.grade_scale_id and self.grade_scale.school_id),
        ]
        for field, school_id in related:
            if school_id and self.school_id and school_id != self.school_id:
                errors[field] = f"{field.replace('_', ' ').title()} must belong to the selected school."
        if self.max_score is not None and self.max_score <= 0:
            errors["max_score"] = "Maximum score must be greater than zero."
        if self.term_id and self.assessment_date:
            if not self.term.start_date <= self.assessment_date <= self.term.end_date:
                errors["assessment_date"] = "Assessment date must fall within the selected term."
        if self.teacher_id and self.classroom_id and self.subject_id and self.term_id:
            is_class_teacher = self.classroom.class_teacher_id == self.teacher_id
            is_assigned = TeacherAssignment.objects.filter(
                academic_year=self.term.academic_year,
                classroom=self.classroom,
                subject=self.subject,
                teacher=self.teacher,
                is_active=True,
            ).exists()
            if not is_class_teacher and not is_assigned:
                errors["teacher"] = "Teacher is not assigned to this class and subject for the academic year."
        if errors:
            raise ValidationError(errors)


class AssessmentScore(TimeStampedModel):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="scores")
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="assessment_scores")
    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    is_absent = models.BooleanField(default=False)
    comment = models.CharField(max_length=255, blank=True)
    entered_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="entered_assessment_scores"
    )

    class Meta:
        ordering = ["student__last_name", "student__first_name"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "student"], name="unique_student_assessment_score")
        ]
        indexes = [models.Index(fields=["assessment", "is_absent"])]

    def __str__(self):
        return f"{self.student.full_name} - {self.assessment.title}"

    def clean(self):
        errors = {}
        if self.assessment_id and self.student_id and self.assessment.school_id != self.student.school_id:
            errors["student"] = "Student must belong to the assessment school."
        if self.is_absent and self.score is not None:
            errors["score"] = "An absent learner cannot also have a score."
        if self.score is not None and self.assessment_id:
            if self.score < 0 or self.score > self.assessment.max_score:
                errors["score"] = f"Score must be between 0 and {self.assessment.max_score}."
        if errors:
            raise ValidationError(errors)

    @property
    def percentage(self):
        if self.is_absent or self.score is None or not self.assessment.max_score:
            return None
        return (self.score / self.assessment.max_score * Decimal("100")).quantize(Decimal("0.01"))

    @property
    def grade_boundary(self):
        percentage = self.percentage
        if percentage is None or not self.assessment.grade_scale_id:
            return None
        boundary_score = percentage.to_integral_value(rounding=ROUND_FLOOR)
        return self.assessment.grade_scale.boundaries.filter(
            min_score__lte=boundary_score, max_score__gte=boundary_score
        ).first()

    @property
    def grade(self):
        boundary = self.grade_boundary
        return boundary.grade if boundary else ""

    @property
    def grade_remark(self):
        boundary = self.grade_boundary
        return boundary.remark if boundary else ""
