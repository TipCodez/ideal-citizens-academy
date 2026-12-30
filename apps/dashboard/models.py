from django.conf import settings
from django.db import models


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
