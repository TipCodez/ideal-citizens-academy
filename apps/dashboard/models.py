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
