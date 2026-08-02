import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    """Core roles from the SRS §2. Extend as later phases add portals."""
    SUPER_ADMIN = "super_admin", "Platform Super Administrator"
    ADMIN = "admin", "School Administrator"
    HEADTEACHER = "headteacher", "Headteacher"
    ACADEMIC_OFFICER = "academic_officer", "Academic Officer"
    TEACHER = "teacher", "Teacher"
    CLASS_TEACHER = "class_teacher", "Class Teacher"
    STUDENT = "student", "Student"
    PARENT = "parent", "Parent / Guardian"
    ACCOUNTANT = "accountant", "Accountant / Cashier"
    HR_OFFICER = "hr_officer", "HR Officer"
    LIBRARIAN = "librarian", "Librarian"
    RECEPTIONIST = "receptionist", "Receptionist"
    NURSE = "nurse", "School Nurse"
    TRANSPORT_OFFICER = "transport_officer", "Transport Officer / Driver"
    STOREKEEPER = "storekeeper", "Storekeeper"
    COUNSELLOR = "counsellor", "Counsellor"
    AUDITOR = "auditor", "Auditor"


class User(AbstractUser):
    """Custom user model — must exist before the first migration (SRS §7.4)."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=32, choices=Role.choices, default=Role.ADMIN)
    school = models.ForeignKey(
        "organisations.School", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="users",
    )
    campus = models.ForeignKey(
        "organisations.Campus", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="users",
    )
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)
    preferred_language = models.CharField(max_length=10, default="en")
    is_suspended = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["first_name", "last_name"]

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def role_label(self):
        return self.get_role_display()

    @property
    def initials(self):
        first = (self.first_name or self.username or "?")[:1]
        last = (self.last_name or "")[:1]
        return (first + last).upper()
