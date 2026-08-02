from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organisations.models import TimeStampedModel


class AttendanceSession(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        LOCKED = "locked", "Locked"

    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="attendance_sessions")
    campus = models.ForeignKey("organisations.Campus", on_delete=models.PROTECT, related_name="attendance_sessions")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="attendance_sessions")
    classroom = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT, related_name="attendance_sessions")
    date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="submitted_attendance_sessions"
    )
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date", "classroom__name"]
        constraints = [
            models.UniqueConstraint(fields=["classroom", "date"], name="one_attendance_session_per_class_date"),
        ]
        indexes = [models.Index(fields=["school", "date", "status"])]

    def __str__(self):
        return f"{self.classroom.name} - {self.date:%d %b %Y}"

    @property
    def absent_count(self):
        return self.records.filter(status=AttendanceRecord.Status.ABSENT).count()

    @property
    def marked_count(self):
        return self.records.exclude(status=AttendanceRecord.Status.UNMARKED).count()

    def clean(self):
        errors = {}
        if self.campus_id and self.school_id and self.campus.school_id != self.school_id:
            errors["campus"] = "Campus must belong to the selected school."
        if self.classroom_id and self.school_id:
            if self.classroom.school_id != self.school_id:
                errors["classroom"] = "Class must belong to the selected school."
            elif self.campus_id and self.classroom.campus_id != self.campus_id:
                errors["classroom"] = "Class must belong to the selected campus."
        if self.term_id and self.school_id and self.term.academic_year.school_id != self.school_id:
            errors["term"] = "Term must belong to the selected school."
        if self.term_id and self.date and not (self.term.start_date <= self.date <= self.term.end_date):
            errors["date"] = "Attendance date must fall within the selected term."
        if errors:
            raise ValidationError(errors)


class AttendanceRecord(TimeStampedModel):
    class Status(models.TextChoices):
        UNMARKED = "unmarked", "Unmarked"
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        LATE = "late", "Late"
        EXCUSED = "excused", "Excused"

    session = models.ForeignKey(AttendanceSession, on_delete=models.CASCADE, related_name="records")
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="attendance_records")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNMARKED)
    arrival_time = models.TimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="attendance_marks"
    )
    marked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name"]
        constraints = [
            models.UniqueConstraint(fields=["session", "student"], name="unique_student_attendance_record"),
        ]
        indexes = [models.Index(fields=["student", "status"])]

    def __str__(self):
        return f"{self.student.full_name} - {self.get_status_display()}"

    def clean(self):
        if self.student_id and self.session_id and self.student.school_id != self.session.school_id:
            raise ValidationError("Student and attendance session must belong to the same school.")
        if self.status == self.Status.LATE and not self.arrival_time:
            raise ValidationError({"arrival_time": "Arrival time is required when a learner is late."})

