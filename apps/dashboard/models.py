import uuid

from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.organisations.models import TimeStampedModel


class ScheduleItem(TimeStampedModel):
    class Kind(models.TextChoices):
        EXAM = "exam", "Examination"
        HOLIDAY = "holiday", "Holiday"
        BREAK = "break", "School break"
        DATE = "date", "Academic date"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE)
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=120)
    classroom = models.ForeignKey("academics.ClassRoom", null=True, blank=True, on_delete=models.PROTECT)
    subject = models.ForeignKey("academics.Subject", null=True, blank=True, on_delete=models.PROTECT)
    starts = models.DateTimeField()
    ends = models.DateTimeField()
    venue = models.CharField(max_length=120, blank=True)
    seats = models.JSONField(default=dict, blank=True, editable=False)
    instructions = models.TextField(max_length=1600, blank=True)
    published_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["starts", "pk"]
        indexes = [models.Index(fields=["school", "term", "starts"])]

    def __str__(self):
        return self.title

    @property
    def minutes(self):
        return int((self.ends - self.starts).total_seconds() / 60)

    def clean(self):
        if self.term_id and self.term.academic_year.school_id != self.school_id:
            raise ValidationError("Choose a term in the selected school.")
        if any(obj and obj.school_id != self.school_id for obj in (self.classroom, self.subject)):
            raise ValidationError("Class and subject must belong to the selected school.")
        if not self.starts or not self.ends:
            return
        if self.ends <= self.starts:
            raise ValidationError("End time must be later than the start.")
        if self.kind == self.Kind.EXAM:
            if not (self.classroom_id and self.subject_id and self.venue.strip()):
                raise ValidationError("Exams require a class, subject and venue.")
            if self.seats and self.term_id:
                from apps.students.models import Enrollment

                valid = Enrollment.objects.filter(
                    classroom_id=self.classroom_id, academic_year_id=self.term.academic_year_id,
                    status="active", student__school_id=self.school_id,
                    student__index_number__in=self.seats.keys(),
                ).values_list("student__index_number", flat=True)
                if set(valid) != self.seats.keys():
                    raise ValidationError("Seat list includes an index not enrolled in this class and year.")
            if self.term_id and not (self.term.start_date <= timezone.localdate(self.starts)
                                     <= timezone.localdate(self.ends) <= self.term.end_date):
                raise ValidationError("The examination must take place within its term.")
            if timezone.localdate(self.starts) != timezone.localdate(self.ends):
                raise ValidationError("Exams must start and finish on the same day.")
            if ScheduleItem.objects.exclude(pk=self.pk).filter(
                school_id=self.school_id, kind="exam", classroom_id=self.classroom_id,
                published_at__isnull=False, starts__lt=self.ends, ends__gt=self.starts,
            ).exists():
                raise ValidationError("This class already has a published exam at that time.")
        elif self.subject_id:
            raise ValidationError("Select a subject only for examinations.")


class ReadAlert(models.Model):
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE)
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    fingerprint = models.CharField(max_length=100)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["student", "account", "fingerprint"], name="one_read_per_student_alert",
        )]


class StudentCard(TimeStampedModel):
    student = models.OneToOneField("students.Student", on_delete=models.CASCADE)
    enrollment = models.ForeignKey("students.Enrollment", on_delete=models.CASCADE)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    official_photo = models.BinaryField()
    valid_until = models.DateField()
    revoked_at = models.DateTimeField(null=True)

    @property
    def card_number(self):
        return self.token.hex[:10].upper()

    @property
    def valid(self):
        student, enrollment = self.student, self.enrollment
        return (
            not self.revoked_at and self.valid_until >= timezone.localdate()
            and student.status == "active" and student.school.is_active
            and enrollment.student_id == student.pk and enrollment.status == "active"
            and enrollment.academic_year.status == "active"
            and enrollment.academic_year.school_id == student.school_id
            and enrollment.classroom.school_id == student.school_id
            and enrollment.classroom.campus_id == student.campus_id
            and enrollment.classroom.is_active and student.campus.is_active
        )


class StudentRequest(TimeStampedModel):
    class Category(models.TextChoices):
        PERSONAL = "personal", "Correct personal information"
        ATTENDANCE = "attendance", "Correct attendance"
        RESULT = "result", "Missing result or grade review"
        PAYMENT = "payment", "Missing payment or fee question"
        ID = "id", "Lost or replacement student ID"
        DOCUMENT = "document", "Academic document"
        TECHNICAL = "technical", "Technical support"

    class Status(models.TextChoices):
        NEW = "new", "Submitted"
        REVIEW = "review", "Under review"
        RESOLVED = "resolved", "Resolved"
        DECLINED = "declined", "Declined"

    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT)
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT)
    category = models.CharField(max_length=16, choices=Category.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    subject = models.CharField(max_length=120)
    description = models.TextField(max_length=2500)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-updated_at", "-pk"]
        indexes = [models.Index(fields=["school", "category", "status"])]

    @property
    def department(self):
        if self.category == "payment":
            return "Finance"
        if self.category in ("attendance", "result", "document"):
            return "Academic office"
        return "School administration"

    @property
    def closed(self):
        return self.status in ("resolved", "declined")

    def __str__(self):
        return f"REQ-{self.pk:06d}"


class RequestUpdate(TimeStampedModel):
    ticket = models.ForeignKey(StudentRequest, on_delete=models.CASCADE, related_name="updates")
    status = models.CharField(max_length=12, choices=StudentRequest.Status.choices)
    message = models.TextField(max_length=2000)
    staff_reply = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at", "pk"]


class StudentPreferences(models.Model):
    account = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                   related_name="student_preferences")
    email_notices = models.BooleanField(default=True)
    email_results = models.BooleanField(default=True)
    email_support = models.BooleanField(default=True)
    show_learning = models.BooleanField(default=True)
    show_attendance = models.BooleanField(default=True)
    show_payments = models.BooleanField(default=True)


class LearningResource(TimeStampedModel):
    class Kind(models.TextChoices):
        NOTES = "notes", "Lesson notes"
        PAPER = "paper", "Past questions"
        REVISION = "revision", "Revision exercise"
        MATERIAL = "material", "Study material"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE)
    classroom = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT)
    subject = models.ForeignKey("academics.Subject", on_delete=models.PROTECT)
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=150)
    body = models.TextField(max_length=12000, blank=True)
    solution = models.TextField(max_length=6000, blank=True)
    attachment = models.BinaryField(null=True)
    extension = models.CharField(max_length=3, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-published_at", "-pk"]
        indexes = [models.Index(fields=["school", "classroom", "published_at"])]


class StudyPlan(TimeStampedModel):
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE)
    title = models.CharField(max_length=120)
    notes = models.TextField(max_length=1000, blank=True)
    starts = models.DateTimeField()
    minutes = models.PositiveSmallIntegerField(
        choices=[(0, "At start"), (15, "15 minutes before"), (60, "1 hour before"), (1440, "1 day before")],
        default=15,
    )
    remind_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["starts", "pk"]
        indexes = [models.Index(fields=["student", "completed_at", "remind_at"])]


class Clearance(TimeStampedModel):
    enrollment = models.OneToOneField("students.Enrollment", on_delete=models.CASCADE)
    status = models.CharField(max_length=10, choices=[
        ("pending", "Pending review"), ("hold", "On hold"), ("cleared", "Cleared"),
    ], default="pending")
    note = models.TextField(max_length=500, blank=True)


class DepartmentTask(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE)
    role = models.CharField(max_length=32)
    activity = models.CharField(max_length=80)
    reference = models.CharField(max_length=32, blank=True)
    due_on = models.DateField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["due_on", "pk"]
        indexes = [models.Index(fields=["owner", "school", "role", "due_on"])]
