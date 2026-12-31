from django.db import models

from apps.organisations.models import TimeStampedModel


class Notice(TimeStampedModel):
    class Kind(models.TextChoices):
        ANNOUNCEMENT = "announcement", "Announcement"
        EVENT = "event", "Event"

    class Audience(models.TextChoices):
        GUARDIANS = "guardians", "Guardians"
        STUDENTS = "students", "Students"
        BOTH = "both", "Students and guardians"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.ANNOUNCEMENT)
    audience = models.CharField(max_length=12, choices=Audience.choices, default=Audience.GUARDIANS)
    title = models.CharField(max_length=150)
    body = models.TextField(max_length=5000)
    event_at = models.DateTimeField(blank=True, null=True)
    venue = models.CharField(max_length=160, blank=True)
    published_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["school", "published_at"])]

    def __str__(self):
        return self.title


class Delivery(models.Model):
    """References, not rendered mail: check current access before every attempt."""

    class State(models.TextChoices):
        PENDING = "pending"
        SENDING = "sending"
        SENT = "sent"
        FAILED = "failed"
        SKIPPED = "skipped"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE)
    kind = models.CharField(max_length=20)
    source_id = models.PositiveBigIntegerField()
    version = models.CharField(max_length=64, blank=True)
    student_id = models.PositiveBigIntegerField(default=0)
    email = models.EmailField()
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["school", "kind", "source_id", "version", "student_id", "email"],
            name="one_delivery_per_recipient",
        )]
        indexes = [models.Index(fields=["state", "id"])]
