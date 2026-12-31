"""School and family boundaries used both when queuing and when sending."""
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q

from apps.students.models import Guardian, Student

from .models import Notice


def address(value):
    value = (value or "").strip().lower()
    try:
        validate_email(value)
    except ValidationError:
        return ""
    return value if len(value) <= 254 else ""


def account_email(user, school_id, role):
    if (user and user.school_id == school_id and user.role == role and
            user.is_active and not user.is_suspended and not user.is_superuser and not user.is_staff):
        return address(user.email)
    return ""


def student_email(student, preference=None):
    if student.portal_link_blocked or student.status != Student.Status.ACTIVE:
        return ""
    if student.user and student.user.campus_id in (None, student.campus_id):
        preferences = getattr(student.user, "student_preferences", None)
        if preference and preferences and not getattr(preferences, preference):
            return ""
        return account_email(student.user, student.school_id, "student")
    return ""


def guardian_email(guardian, school_id):
    if guardian.school_id != school_id or guardian.portal_link_blocked:
        return ""
    if guardian.user_id:
        return account_email(guardian.user, school_id, "parent")
    return address(guardian.email)


def family(student, kind):
    financial = kind in ("invoice", "receipt")
    if not financial and student.status != Student.Status.ACTIVE:
        return set()
    recipients = set()
    if not financial:
        recipients.add(student_email(student, "email_results" if kind in ("assessment", "report") else None))
    for link in student.guardian_links.all():
        if financial:
            allowed = link.receives_financial_updates
        elif kind == "admission":
            allowed = link.is_primary
        else:
            allowed = link.receives_academic_updates
        if allowed:
            recipients.add(guardian_email(link.guardian, student.school_id))
    return recipients - {""}


def notice_addresses(notice, *, only=None):
    school = notice.school_id
    result = set()
    if notice.audience in (Notice.Audience.STUDENTS, Notice.Audience.BOTH):
        students = Student.objects.filter(school_id=school, status="active").select_related("user__student_preferences")
        if only:
            students = students.filter(user__email__iexact=only)
        result.update(student_email(s, "email_notices") for s in students.iterator())
    if notice.audience in (Notice.Audience.GUARDIANS, Notice.Audience.BOTH):
        guardians = Guardian.objects.filter(
            school_id=school, student_links__student__school_id=school,
            student_links__student__status="active",
        ).select_related("user").distinct()
        if only:
            guardians = guardians.filter(Q(user__email__iexact=only) | Q(email__iexact=only))
        result.update(guardian_email(g, school) for g in guardians.iterator())
    result.discard("")
    return result.intersection({only}) if only else result
