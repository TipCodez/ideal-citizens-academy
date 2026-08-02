import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.organisations.models import TimeStampedModel


class AdmissionApplication(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under review"
        WAITLISTED = "waitlisted", "Wait-listed"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CONVERTED = "converted", "Converted"
        WITHDRAWN = "withdrawn", "Withdrawn"

    class Source(models.TextChoices):
        OFFICE = "office", "Office / assisted entry"
        ONLINE = "online", "Online application"

    class FeeStatus(models.TextChoices):
        NOT_REQUIRED = "not_required", "Not required"
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        WAIVED = "waived", "Waived"

    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="admission_applications")
    campus = models.ForeignKey("organisations.Campus", on_delete=models.PROTECT, related_name="admission_applications")
    application_number = models.CharField(max_length=40, blank=True)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.OFFICE)
    academic_year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="admission_applications")
    preferred_class = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT, related_name="admission_applications")

    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=12, choices=[("female", "Female"), ("male", "Male"), ("other", "Other / prefer not to say")])
    previous_school = models.CharField(max_length=150, blank=True)
    home_address = models.CharField(max_length=255, blank=True)
    medical_notes = models.TextField(blank=True)

    guardian_first_name = models.CharField(max_length=80)
    guardian_last_name = models.CharField(max_length=80)
    guardian_relationship = models.CharField(
        max_length=20,
        choices=[("mother", "Mother"), ("father", "Father"), ("guardian", "Guardian"), ("grandparent", "Grandparent"), ("other", "Other")],
    )
    guardian_phone = models.CharField(max_length=30)
    guardian_email = models.EmailField(blank=True)
    guardian_address = models.CharField(max_length=255, blank=True)

    fee_status = models.CharField(max_length=16, choices=FeeStatus.choices, default=FeeStatus.PENDING)
    fee_reference = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    internal_notes = models.TextField(blank=True)
    converted_student = models.OneToOneField(
        "students.Student", on_delete=models.PROTECT, null=True, blank=True, related_name="source_application"
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["school", "application_number"], name="unique_school_application_number"),
        ]
        indexes = [
            models.Index(fields=["school", "status"]),
            models.Index(fields=["application_number"]),
            models.Index(fields=["last_name", "first_name"]),
        ]

    def __str__(self):
        return f"{self.application_number or 'New application'} - {self.full_name}"

    @property
    def full_name(self):
        return " ".join(part for part in [self.first_name, self.middle_name, self.last_name] if part)

    def clean(self):
        errors = {}
        if self.campus_id and self.school_id and self.campus.school_id != self.school_id:
            errors["campus"] = "Campus must belong to the selected school."
        if self.academic_year_id and self.school_id and self.academic_year.school_id != self.school_id:
            errors["academic_year"] = "Academic year must belong to the selected school."
        if self.preferred_class_id and self.school_id:
            if self.preferred_class.school_id != self.school_id:
                errors["preferred_class"] = "Class must belong to the selected school."
            elif self.campus_id and self.preferred_class.campus_id != self.campus_id:
                errors["preferred_class"] = "Class must belong to the selected campus."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.application_number:
            self.application_number = f"{self.school.code}-APP-{timezone.now().year}-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)


class ApplicantDocument(TimeStampedModel):
    class DocumentType(models.TextChoices):
        BIRTH_CERTIFICATE = "birth_certificate", "Birth certificate"
        REPORT = "previous_report", "Previous school report"
        PHOTO = "photo", "Passport photograph"
        IMMUNISATION = "immunisation", "Immunisation record"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    application = models.ForeignKey(AdmissionApplication, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=24, choices=DocumentType.choices)
    file = models.FileField(upload_to="admissions/documents/%Y/%m/")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    verification_notes = models.CharField(max_length=255, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_admission_documents"
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["document_type", "created_at"]

    def __str__(self):
        return f"{self.get_document_type_display()} - {self.application.application_number}"


class AdmissionInterview(TimeStampedModel):
    class Outcome(models.TextChoices):
        PENDING = "pending", "Pending"
        RECOMMEND = "recommend", "Recommend admission"
        HOLD = "hold", "Hold for review"
        NOT_RECOMMENDED = "not_recommended", "Not recommended"

    application = models.ForeignKey(AdmissionApplication, on_delete=models.CASCADE, related_name="interviews")
    scheduled_at = models.DateTimeField()
    interviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="admission_interviews"
    )
    score = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(100)])
    outcome = models.CharField(max_length=20, choices=Outcome.choices, default=Outcome.PENDING)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-scheduled_at"]

    def __str__(self):
        return f"Interview for {self.application.application_number}"


class AdmissionDecision(TimeStampedModel):
    class Decision(models.TextChoices):
        APPROVED = "approved", "Approve"
        WAITLISTED = "waitlisted", "Wait-list"
        REJECTED = "rejected", "Reject"

    application = models.OneToOneField(AdmissionApplication, on_delete=models.CASCADE, related_name="decision")
    decision = models.CharField(max_length=12, choices=Decision.choices)
    reason = models.TextField()
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="admission_decisions")
    decided_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.get_decision_display()} - {self.application.application_number}"


class AdmissionOffer(TimeStampedModel):
    application = models.OneToOneField(AdmissionApplication, on_delete=models.CASCADE, related_name="offer")
    reference = models.CharField(max_length=50, unique=True)
    expires_on = models.DateField()
    conditions = models.TextField(blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by_name = models.CharField(max_length=160, blank=True)

    def __str__(self):
        return f"Offer {self.reference}"
