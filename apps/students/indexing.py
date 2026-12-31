"""Permanent student identifiers. Keep the v1 rules stable for historical backfills."""
import re

from django.core.exceptions import ValidationError
from django.db.models import DateField


def allocate_index(student, sequence_model, using="default"):
    # Counters belong to the visible series, even if schools share a prefix.
    prefix = re.sub("[^A-Z]", "", student.school.code.upper())[:3].ljust(3, "X")
    year = DateField().to_python(student.admission_date).year % 100
    sequence, _ = sequence_model.objects.using(using).select_for_update().get_or_create(
        series=f"{prefix}{year:02d}"
    )
    if sequence.last_serial >= 9999:
        raise ValidationError("The index number series for this year is full.")
    sequence.last_serial += 1
    sequence.save(using=using, update_fields=["last_serial"])
    return f"{prefix}{sequence.last_serial:04d}{year:02d}"
