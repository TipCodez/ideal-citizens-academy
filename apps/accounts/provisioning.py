"""Portal account creation and conservative reconciliation of school records."""
from dataclasses import dataclass
from secrets import token_hex

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.audit.utils import log_action
from apps.notifications.services import notify_account
from apps.students.models import Guardian, Student
from .models import User


@dataclass(frozen=True)
class Plan:
    action: str
    reason: str
    account: User | None = None


def eligible_profiles(model, school_id):
    qs = model.objects.filter(school_id=school_id, user__isnull=True)
    if model is Student:
        return qs.filter(status=Student.Status.ACTIVE)
    return qs.filter(
        student_links__student__school_id=school_id,
        student_links__student__status=Student.Status.ACTIVE,
    ).distinct()


def _same_name(profile, user):
    return all(
        a.strip() and a.strip().casefold() == b.strip().casefold()
        for a, b in [(profile.first_name, user.first_name), (profile.last_name, user.last_name)]
    )


def _candidate(profile, candidate):
    student = isinstance(profile, Student)
    if (
        candidate.role != ("student" if student else "parent")
        or candidate.school_id != profile.school_id or not candidate.is_active or candidate.is_suspended
        or candidate.is_staff or candidate.is_superuser or not _same_name(profile, candidate)
        or (student and candidate.campus_id and candidate.campus_id != profile.campus_id)
        or hasattr(candidate, "student_profile") or hasattr(candidate, "guardian_profile")
    ):
        return Plan("review", "Account identity, access or existing link needs verification.")
    if not student and not (
        profile.email and profile.phone and candidate.email.casefold() == profile.email.casefold()
        and candidate.phone == profile.phone
    ):
        return Plan("review", "Verify guardian name, email and phone.")
    return Plan("link", "Matching account", candidate)


def plan(profile):
    if profile.user_id:
        return Plan("linked", "Already linked", profile.user)
    if profile.portal_link_blocked:
        return Plan("review", "Manually disconnected. Verify before restoring access.")
    school = profile.school_id
    if isinstance(profile, Student):
        if profile.status != Student.Status.ACTIVE:
            return Plan("skip", "Student is not active.")
        username = User.normalize_username(profile.admission_number.strip())
        try:
            User._meta.get_field("username").clean(username, None)
        except ValidationError:
            return Plan("review", "Check admission number format.")
        if Student.objects.filter(school_id=school, admission_number__iexact=username).exclude(pk=profile.pk).exists():
            return Plan("review", "Duplicate admission number.")
        matches = User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username))
        candidates = list(matches[:2])
        if len(candidates) > 1:
            return Plan("review", "Multiple sign-in identifiers match.")
        if candidates:
            match = candidates[0]
            if match.school_id == school:
                if match.username.casefold() != username.casefold():
                    return Plan("review", "Admission number conflicts with an email address.")
                return _candidate(profile, match)
            qualified = f"{username}.school{school}"
            if User.objects.filter(Q(username__iexact=qualified) | Q(email__iexact=qualified)).exists():
                return Plan("review", "School-qualified username already exists.")
        if User.objects.filter(
            school_id=school, role="student", student_profile__isnull=True,
            first_name__iexact=profile.first_name, last_name__iexact=profile.last_name,
        ).exists():
            return Plan("review", "Possible existing login with a different username.")
        if candidates:
            return Plan("create", "School-qualified username")
    else:
        if not profile.student_links.filter(student__school_id=school, student__status="active").exists():
            return Plan("skip", "No active learner.")
        if not profile.phone.strip():
            return Plan("review", "Check guardian phone number.")
        contact = Q(phone=profile.phone)
        if profile.email:
            contact |= Q(email__iexact=profile.email)
        if Guardian.objects.filter(contact, school_id=school).exclude(pk=profile.pk).exists():
            return Plan("review", "Multiple guardian records share contact information.")
        candidates = list(User.objects.filter(contact, school_id=school, role="parent")[:2])
        if len(candidates) > 1:
            return Plan("review", "Multiple parent accounts share contact information.")
        if candidates:
            return _candidate(profile, candidates[0])
        if User.objects.filter(
            school_id=school, role="parent", guardian_profile__isnull=True,
            first_name__iexact=profile.first_name, last_name__iexact=profile.last_name,
        ).exists():
            return Plan("review", "Possible existing parent login with different contact details.")
    return Plan("create", "New portal account")


def _new_user(profile, student_email=""):
    student = isinstance(profile, Student)
    if student:
        username = User.normalize_username(profile.admission_number.strip())
        if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username)).exists():
            username = f"{username}.school{profile.school_id}"
    else:
        username = f"guardian-{profile.school_id}-{token_hex(5)}"
    if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username)).exists():
        raise ValidationError("Username unavailable.")
    return User.objects.create_user(
        username=username, password=None, must_change_password=True,
        school_id=profile.school_id, campus_id=profile.campus_id if student else None,
        first_name=profile.first_name, last_name=profile.last_name,
        phone="" if student else profile.phone, email=student_email if student else profile.email,
        role="student" if student else "parent",
    )


@transaction.atomic
def provision(profile, actor=None, *, expected_user_id=None, student_email=""):
    record = type(profile).objects.select_for_update().get(pk=profile.pk)
    result = plan(record)
    if expected_user_id and (result.action != "link" or result.account.pk != expected_user_id):
        return Plan("review", "Login could not be verified.")
    if result.action not in {"create", "link"}:
        return result
    try:
        with transaction.atomic():
            if result.account:
                account = User.objects.select_for_update().get(pk=result.account.pk)
                # Recheck after acquiring the lock, including concurrent assignments.
                checked = plan(record)
                if checked.action != "link" or checked.account.pk != account.pk:
                    return Plan("review", "Account changed during registration.")
            else:
                account = _new_user(record, student_email)
            record.user = account
            record.save(update_fields=["user", "updated_at"])
    except (ValidationError, IntegrityError):
        return Plan("review", "Account conflict. Verify the record before linking.")
    profile.user = account
    if actor and not expected_user_id:
        notify_account(account)
    log_action(actor, result.action if result.action == "create" else "update", account,
               f"Portal {result.action} for {record._meta.model_name} #{record.pk} in school #{record.school_id}.")
    return Plan(result.action, result.reason, account)


@transaction.atomic
def provision_family(student, actor, *, student_email=""):
    if student.status != Student.Status.ACTIVE:
        return []
    results = [provision(student, actor, student_email=student_email)]
    guardians = Guardian.objects.filter(school_id=student.school_id, student_links__student=student).order_by("pk")
    for guardian in guardians:
        results.append(provision(guardian, actor))
    return results


def reconcile_login(user):
    """Only attach the authenticated login itself, never create accounts on login."""
    if not user.school_id or user.is_staff or user.is_superuser:
        return
    if user.role == "student":
        candidates = eligible_profiles(Student, user.school_id).filter(admission_number__iexact=user.username)
    elif user.role == "parent" and user.email and user.phone:
        candidates = eligible_profiles(Guardian, user.school_id).filter(email__iexact=user.email, phone=user.phone)
    else:
        return
    matches = list(candidates[:2])
    if len(matches) == 1:
        provision(matches[0], user, expected_user_id=user.pk)
