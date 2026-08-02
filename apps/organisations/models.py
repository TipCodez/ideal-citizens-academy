from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="%(app_label)s_%(class)s_created",
    )

    class Meta:
        abstract = True


class School(TimeStampedModel):
    """Root tenant (SRS §6.1)."""

    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20, unique=True)
    motto = models.CharField(max_length=150, blank=True)
    logo = models.ImageField(upload_to="branding/", blank=True, null=True)
    primary_color = models.CharField(max_length=7, default="#092A48")
    accent_color = models.CharField(max_length=7, default="#1768B3")
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    timezone = models.CharField(max_length=50, default="Africa/Accra")
    currency = models.CharField(max_length=10, default="GHS")
    established_year = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def campus_count(self):
        return self.campuses.count()


class Campus(TimeStampedModel):
    """Branch boundary (SRS §6.1)."""

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="campuses")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20)
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    is_main = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_main", "name"]
        unique_together = [("school", "code")]

    def __str__(self):
        return f"{self.name} ({self.school.code})"
