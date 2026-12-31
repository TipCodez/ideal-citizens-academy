import uuid

from django.core.exceptions import ValidationError
from django.db import models, transaction

from apps.organisations.models import TimeStampedModel


class IndexSequence(models.Model):
    series = models.CharField(max_length=12, primary_key=True)
    last_serial = models.PositiveIntegerField(default=0)


class Student(TimeStampedModel):
    class Gender(models.TextChoices):
        FEMALE = "female", "Female"
        MALE = "male", "Male"

    class Status(models.TextChoices):
        APPLICANT = "applicant", "Applicant"
        ACTIVE = "active", "Active"
        WITHDRAWN = "withdrawn", "Withdrawn"
        GRADUATED = "graduated", "Graduated"
        SUSPENDED = "suspended", "Suspended"

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    portal_link_blocked = models.BooleanField(default=False, editable=False)
    user = models.OneToOneField(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="student_profile", limit_choices_to={"role": "student"},
    )
    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="students")
    campus = models.ForeignKey("organisations.Campus", on_delete=models.PROTECT, related_name="students")
    admission_number = models.CharField(max_length=30)
    index_number = models.CharField(max_length=9, unique=True, null=True, editable=False)
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=12, choices=Gender.choices)
    photo = models.ImageField(upload_to="students/photos/", blank=True, null=True)
    admission_date = models.DateField()
    previous_school = models.CharField(max_length=150, blank=True)
    address = models.CharField(max_length=255, blank=True)
    medical_notes = models.TextField(blank=True, help_text="Restricted summary for authorised staff.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "admission_number"], name="unique_student_admission_number"),
        ]
        indexes = [
            models.Index(fields=["school", "status"]),
            models.Index(fields=["last_name", "first_name"]),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.admission_number})"

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .indexing import allocate_index

        fields = kwargs.get("update_fields")
        if self._state.adding:
            self.index_number = None
        elif fields is None or "status" in fields or "index_number" in fields:
            self.index_number = Student.objects.select_for_update().values_list(
                "index_number", flat=True
            ).get(pk=self.pk)
        if not self.index_number and self.status == self.Status.ACTIVE and (fields is None or "status" in fields):
            self.index_number = allocate_index(self, IndexSequence)
            if fields is not None:
                kwargs["update_fields"] = set(fields) | {"index_number"}
        super().save(*args, **kwargs)

    @property
    def full_name(self):
        return " ".join(part for part in [self.first_name, self.middle_name, self.last_name] if part)

    @property
    def current_enrollment(self):
        return self.enrollments.filter(status=Enrollment.Status.ACTIVE).select_related("classroom", "academic_year").first()

    def clean(self):
        if self.campus_id and self.school_id and self.campus.school_id != self.school_id:
            raise ValidationError({"campus": "The selected campus does not belong to this school."})
        if self.user_id and (
            self.user.role != "student" or self.user.school_id != self.school_id
            or (self.user.campus_id and self.user.campus_id != self.campus_id)
        ):
            raise ValidationError("The portal account must be a student at the same school and campus.")


class StudentPortrait(models.Model):
    """A small, private, re-encoded profile picture independent of public media storage."""
    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name="portrait")
    image = models.BinaryField()


class EmailChange(models.Model):
    account = models.OneToOneField("accounts.User", on_delete=models.CASCADE)
    address = models.EmailField()
    digest = models.CharField(max_length=64)
    requested_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    window_start = models.DateTimeField()
    sent = models.PositiveSmallIntegerField(default=0)


class Guardian(TimeStampedModel):
    portal_link_blocked = models.BooleanField(default=False, editable=False)
    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="guardians")
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    phone = models.CharField(max_length=30)
    alternate_phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    occupation = models.CharField(max_length=100, blank=True)
    address = models.CharField(max_length=255, blank=True)
    user = models.OneToOneField(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="guardian_profile"
    )

    class Meta:
        ordering = ["last_name", "first_name"]
        indexes = [models.Index(fields=["school", "phone"])]

    def __str__(self):
        return f"{self.first_name} {self.last_name}"


class StudentGuardian(TimeStampedModel):
    class Relationship(models.TextChoices):
        MOTHER = "mother", "Mother"
        FATHER = "father", "Father"
        GUARDIAN = "guardian", "Guardian"
        GRANDPARENT = "grandparent", "Grandparent"
        SIBLING = "sibling", "Sibling"
        OTHER = "other", "Other"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="guardian_links")
    guardian = models.ForeignKey(Guardian, on_delete=models.CASCADE, related_name="student_links")
    relationship = models.CharField(max_length=20, choices=Relationship.choices)
    is_primary = models.BooleanField(default=False)
    can_pick_up = models.BooleanField(default=True)
    receives_academic_updates = models.BooleanField(default=True)
    receives_financial_updates = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "guardian__last_name"]
        constraints = [
            models.UniqueConstraint(fields=["student", "guardian"], name="unique_student_guardian_link"),
        ]

    def __str__(self):
        return f"{self.guardian} - {self.get_relationship_display()} of {self.student.full_name}"

    def clean(self):
        if self.student_id and self.guardian_id and self.student.school_id != self.guardian.school_id:
            raise ValidationError("Student and guardian must belong to the same school.")


class EmergencyContact(TimeStampedModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="emergency_contacts")
    name = models.CharField(max_length=160)
    relationship = models.CharField(max_length=60)
    phone = models.CharField(max_length=30)
    alternate_phone = models.CharField(max_length=30, blank=True)
    priority = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["priority", "name"]

    def __str__(self):
        return f"{self.name} ({self.relationship})"


class Enrollment(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        TRANSFERRED = "transferred", "Transferred"
        WITHDRAWN = "withdrawn", "Withdrawn"

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="enrollments")
    academic_year = models.ForeignKey("academics.AcademicYear", on_delete=models.PROTECT, related_name="enrollments")
    classroom = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT, related_name="enrollments")
    enrolled_on = models.DateField()
    roll_number = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["-academic_year__start_date", "classroom__name", "student__last_name"]
        constraints = [
            models.UniqueConstraint(fields=["student", "academic_year"], name="one_enrollment_per_student_year"),
        ]
        indexes = [models.Index(fields=["classroom", "status"])]

    @transaction.atomic
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.status == self.Status.ACTIVE and not self.student.index_number:
            from .indexing import allocate_index

            student = Student.objects.select_for_update().get(pk=self.student_id)
            if not student.index_number:
                student.index_number = allocate_index(student, IndexSequence)
                Student.objects.filter(pk=student.pk).update(index_number=student.index_number)
            self.student.index_number = student.index_number

    def __str__(self):
        return f"{self.student.full_name} - {self.classroom.name} ({self.academic_year.name})"

    def clean(self):
        errors = {}
        if self.student_id and self.academic_year_id and self.student.school_id != self.academic_year.school_id:
            errors["academic_year"] = "Academic year must belong to the student's school."
        if self.student_id and self.classroom_id:
            if self.student.school_id != self.classroom.school_id:
                errors["classroom"] = "Class must belong to the student's school."
            elif self.student.campus_id != self.classroom.campus_id:
                errors["classroom"] = "Class must belong to the student's campus."
        if errors:
            raise ValidationError(errors)

