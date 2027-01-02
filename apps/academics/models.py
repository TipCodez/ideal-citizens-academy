from django.db import models

from apps.organisations.models import TimeStampedModel


class AcademicYear(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="academic_years")
    name = models.CharField(max_length=20, help_text="e.g. 2026/2027")
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        ordering = ["-start_date"]
        unique_together = [("school", "name")]

    def __str__(self):
        return f"{self.name} ({self.school.code})"

    @property
    def term_count(self):
        return self.terms.count()


class Term(TimeStampedModel):
    class Status(models.TextChoices):
        UPCOMING = "upcoming", "Upcoming"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    academic_year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name="terms")
    name = models.CharField(max_length=50, help_text="e.g. Term 1")
    sequence = models.PositiveSmallIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UPCOMING)

    class Meta:
        ordering = ["academic_year", "sequence"]
        unique_together = [("academic_year", "sequence")]

    def __str__(self):
        return f"{self.name} · {self.academic_year.name}"


class EducationLevel(TimeStampedModel):
    """Nursery, Kindergarten, Primary, JHS (SRS §3.1)."""

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="education_levels")
    name = models.CharField(max_length=60)
    order = models.PositiveSmallIntegerField(default=0, help_text="Progression order, lowest first.")

    class Meta:
        ordering = ["order", "name"]
        unique_together = [("school", "name")]

    def __str__(self):
        return self.name


class ClassRoom(TimeStampedModel):
    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="classrooms")
    campus = models.ForeignKey("organisations.Campus", on_delete=models.CASCADE, related_name="classrooms")
    level = models.ForeignKey(EducationLevel, on_delete=models.PROTECT, related_name="classrooms")
    name = models.CharField(max_length=60, help_text="e.g. Basic 4A")
    stream = models.CharField(max_length=30, blank=True, help_text="e.g. A, B, Gold")
    capacity = models.PositiveSmallIntegerField(default=35)
    room_number = models.CharField(max_length=30, blank=True)
    class_teacher = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="classes_led", limit_choices_to={"role__in": ["teacher", "class_teacher"]},
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["level__order", "name"]
        unique_together = [("school", "campus", "name")]

    def __str__(self):
        return self.name

    @property
    def enrolled_count(self):
        return self.enrollments.filter(status="active").count()


class Subject(TimeStampedModel):
    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="subjects")
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20)
    levels = models.ManyToManyField(EducationLevel, related_name="subjects", blank=True)
    is_core = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        unique_together = [("school", "code")]

    def __str__(self):
        return f"{self.name} ({self.code})"


class TeacherAssignment(TimeStampedModel):
    """Dated teaching responsibility used by attendance and later assessment permissions."""

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="teacher_assignments")
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="teacher_assignments")
    classroom = models.ForeignKey(ClassRoom, on_delete=models.PROTECT, related_name="teacher_assignments")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="teacher_assignments")
    teacher = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
        limit_choices_to={"role__in": ["teacher", "class_teacher", "academic_officer"]},
    )
    is_primary = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["classroom__name", "subject__name", "teacher__last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "classroom", "subject", "teacher"],
                name="unique_teacher_assignment",
            )
        ]
        indexes = [models.Index(fields=["school", "academic_year", "is_active"])]

    def __str__(self):
        return f"{self.teacher} - {self.subject.name} / {self.classroom.name}"

    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}
        if self.academic_year_id and self.school_id and self.academic_year.school_id != self.school_id:
            errors["academic_year"] = "Academic year must belong to the selected school."
        if self.classroom_id and self.school_id and self.classroom.school_id != self.school_id:
            errors["classroom"] = "Class must belong to the selected school."
        if self.subject_id and self.school_id and self.subject.school_id != self.school_id:
            errors["subject"] = "Subject must belong to the selected school."
        if self.teacher_id and self.school_id and self.teacher.school_id != self.school_id:
            errors["teacher"] = "Teacher must belong to the selected school."
        if errors:
            raise ValidationError(errors)


class TimetableEntry(TimeStampedModel):
    class Weekday(models.IntegerChoices):
        MONDAY = 1, "Monday"
        TUESDAY = 2, "Tuesday"
        WEDNESDAY = 3, "Wednesday"
        THURSDAY = 4, "Thursday"
        FRIDAY = 5, "Friday"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="timetable_entries")
    campus = models.ForeignKey("organisations.Campus", on_delete=models.PROTECT, related_name="timetable_entries")
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name="timetable_entries")
    classroom = models.ForeignKey(ClassRoom, on_delete=models.PROTECT, related_name="timetable_entries")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="timetable_entries")
    teacher = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="timetable_entries")
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["weekday", "start_time", "classroom__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["term", "classroom", "weekday", "start_time"],
                name="unique_class_timetable_start",
            ),
            models.UniqueConstraint(
                fields=["term", "teacher", "weekday", "start_time"],
                name="unique_teacher_timetable_start",
            ),
        ]
        indexes = [models.Index(fields=["school", "term", "weekday", "is_active"])]

    def __str__(self):
        return f"{self.get_weekday_display()} {self.start_time:%H:%M} - {self.subject.name} / {self.classroom.name}"

    def clean(self):
        from django.core.exceptions import ValidationError
        from django.db.models import Q

        errors = {}
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            errors["end_time"] = "End time must be later than start time."
        related = [
            ("campus", self.campus_id and self.campus.school_id),
            ("term", self.term_id and self.term.academic_year.school_id),
            ("classroom", self.classroom_id and self.classroom.school_id),
            ("subject", self.subject_id and self.subject.school_id),
            ("teacher", self.teacher_id and self.teacher.school_id),
        ]
        for field, school_id in related:
            if school_id and self.school_id and school_id != self.school_id:
                errors[field] = f"{field.replace('_', ' ').title()} must belong to the selected school."
        if self.classroom_id and self.campus_id and self.classroom.campus_id != self.campus_id:
            errors["classroom"] = "Class must belong to the selected campus."
        if self.subject_id and self.classroom_id and self.subject.levels.exists() and not self.subject.levels.filter(pk=self.classroom.level_id).exists():
            errors["subject"] = "This subject is not offered at the class education level."
        if not errors and all([self.term_id, self.weekday, self.start_time, self.end_time, self.classroom_id, self.teacher_id]):
            conflicts = type(self).objects.filter(
                term=self.term,
                weekday=self.weekday,
                is_active=True,
                start_time__lt=self.end_time,
                end_time__gt=self.start_time,
            ).filter(Q(classroom=self.classroom) | Q(teacher=self.teacher))
            if self.pk:
                conflicts = conflicts.exclude(pk=self.pk)
            if conflicts.exists():
                errors["start_time"] = "This overlaps another lesson for the class or teacher."
        if errors:
            raise ValidationError(errors)


class HomeworkAssignment(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CLOSED = "closed", "Closed"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="homework_assignments")
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name="homework_assignments")
    classroom = models.ForeignKey(ClassRoom, on_delete=models.PROTECT, related_name="homework_assignments")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="homework_assignments")
    teacher = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="homework_assignments")
    title = models.CharField(max_length=160)
    instructions = models.TextField()
    assigned_on = models.DateField()
    due_at = models.DateTimeField()
    attachment = models.FileField(upload_to="homework/%Y/%m/", blank=True, null=True)
    online_submission = models.BooleanField(
        default=False, verbose_name="Accept online submissions",
        help_text="Students can submit text or a photo by the deadline. Returned work can be revised until you close the assignment.",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    published_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="published_homework_assignments"
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-assigned_on", "due_at", "classroom__name"]
        indexes = [
            models.Index(fields=["school", "status", "due_at"]),
            models.Index(fields=["classroom", "term", "status"]),
        ]

    def __str__(self):
        return f"{self.title} - {self.classroom.name}"

    @property
    def is_overdue(self):
        from django.utils import timezone

        return self.status == self.Status.PUBLISHED and self.due_at < timezone.now()

    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}
        related = [
            ("term", self.term_id and self.term.academic_year.school_id),
            ("classroom", self.classroom_id and self.classroom.school_id),
            ("subject", self.subject_id and self.subject.school_id),
            ("teacher", self.teacher_id and self.teacher.school_id),
        ]
        for field, school_id in related:
            if school_id and self.school_id and school_id != self.school_id:
                errors[field] = f"{field.title()} must belong to the selected school."
        if self.assigned_on and self.due_at and self.due_at.date() < self.assigned_on:
            errors["due_at"] = "Due date cannot be earlier than the assigned date."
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


class HomeworkAttempt(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        RETURNED = "returned", "Revision requested"
        REVIEWED = "reviewed", "Reviewed"

    homework = models.ForeignKey(HomeworkAssignment, on_delete=models.PROTECT, related_name="attempts")
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="homework_attempts")
    number = models.PositiveIntegerField(default=1)
    answer = models.TextField(blank=True, max_length=10000)
    photo = models.BinaryField(null=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True)
    feedback = models.TextField(blank=True, max_length=2000)
    reviewed_at = models.DateTimeField(null=True)
    reviewed_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["homework", "student", "number"], name="unique_homework_attempt"),
            models.CheckConstraint(
                condition=(
                    models.Q(status="draft", submitted_at__isnull=True, reviewed_at__isnull=True)
                    | models.Q(status="submitted", submitted_at__isnull=False, reviewed_at__isnull=True)
                    | models.Q(status__in=["returned", "reviewed"], submitted_at__isnull=False, reviewed_at__isnull=False)
                ), name="homework_attempt_timestamps",
            ),
        ]

    def __str__(self):
        return f"Homework {self.homework_id}, submission {self.pk}"


class GradeScale(TimeStampedModel):
    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="grade_scales")
    name = models.CharField(max_length=60, help_text="e.g. Standard 9-point scale")
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        unique_together = [("school", "name")]

    def __str__(self):
        return self.name


class GradeBoundary(TimeStampedModel):
    grade_scale = models.ForeignKey(GradeScale, on_delete=models.CASCADE, related_name="boundaries")
    grade = models.CharField(max_length=5, help_text="e.g. A1, B2, C4")
    min_score = models.PositiveSmallIntegerField()
    max_score = models.PositiveSmallIntegerField()
    remark = models.CharField(max_length=60, blank=True, help_text="e.g. Excellent")

    class Meta:
        ordering = ["-max_score"]

    def __str__(self):
        return f"{self.grade} ({self.min_score}-{self.max_score})"
