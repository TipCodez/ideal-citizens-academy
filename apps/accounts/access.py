"""Staff handoff of portal credentials and mandatory first sign-in."""
import secrets
from collections import Counter

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from apps.audit.utils import log_action
from apps.notifications.services import notify_account
from apps.organisations.models import School
from apps.students.models import Guardian, Student
from .forms import FirstPasswordForm
from .models import User
from .permissions import ADMIN_ROLES, SCHOOL_LEADERSHIP_ROLES, has_role, role_required
from .provisioning import plan, provision


def _schools(actor):
    schools = School.objects.filter(is_active=True)
    return schools if has_role(actor, "super_admin") else schools.filter(pk=actor.school_id)


def _pk(value):
    if not value.isdecimal() or len(value) > 18:
        raise Http404
    return int(value)


def _profiles(school, model):
    qs = model.objects.filter(school=school)
    if model is Student:
        return qs.filter(status=Student.Status.ACTIVE)
    return qs.filter(student_links__student__school=school, student_links__student__status="active").distinct()


def _can_issue(account):
    return (
        account.is_active and not account.is_suspended and not account.is_staff and not account.is_superuser
        and (not account.has_usable_password() or (account.must_change_password and account.temporary_password_expired))
    )


def _matches(profile, account):
    if account.school_id != profile.school_id:
        return False
    if isinstance(profile, Student):
        return account.role == "student" and account.campus_id in (None, profile.campus_id)
    return account.role == "parent"


@never_cache
@role_required(*SCHOOL_LEADERSHIP_ROLES)
@require_http_methods(["GET", "POST"])
def portal_access(request):
    schools = _schools(request.user)
    school_id = request.GET.get("school")
    school = get_object_or_404(schools, pk=_pk(school_id)) if school_id else schools.first()
    if not school:
        return HttpResponseForbidden("An active school is required.")
    admin = has_role(request.user, *ADMIN_ROLES)
    students = _profiles(school, Student)
    guardians = _profiles(school, Guardian)
    student_id = request.GET.get("student")
    student = get_object_or_404(students, pk=_pk(student_id)) if student_id else None
    kind = request.GET.get("kind", "student")
    if kind not in {"student", "guardian", "orphan"} or student:
        kind = "student"
    if kind == "orphan" and not admin:
        return HttpResponseForbidden()
    orphans = User.objects.filter(
        school=school, role__in=["student", "parent"], is_staff=False, is_superuser=False,
        student_profile__isnull=True, guardian_profile__isnull=True,
    )
    query = request.GET.get("q", "").strip()[:100]
    pending = request.GET.get("pending") == "1"
    if student:
        records = [student, *guardians.filter(student_links__student=student).select_related("user")]
    else:
        records = {"student": students, "guardian": guardians, "orphan": orphans}[kind]
        if query:
            search = Q(first_name__icontains=query) | Q(last_name__icontains=query)
            search |= Q(username__icontains=query) if kind == "orphan" else Q(user__username__icontains=query)
            if kind == "student":
                search |= Q(admission_number__icontains=query)
            records = records.filter(search)
        if kind != "orphan":
            records = records.select_related("user")
            if pending:
                records = records.filter(user__isnull=True)
        records = records.order_by("last_name", "first_name", "pk")
    page = Paginator(records, 12).get_page(request.GET.get("page"))
    if request.method == "POST":
        if not admin or kind == "orphan":
            return HttpResponseForbidden()
        # Only process the visible, explicitly submitted records, even if pagination changed.
        selected = set(request.POST.getlist("profile"))
        counts = Counter(
            provision(record, request.user).action for record in page
            if not record.user_id and f"{record._meta.model_name}:{record.pk}" in selected
        )
        messages.info(request, f"Created: {counts['create']}. Linked: {counts['link']}. Review: {counts['review']}.")
        return redirect(request.get_full_path())
    rows = []
    for profile in page:
        if kind == "orphan":
            rows.append({"orphan": profile})
            continue
        result = plan(profile)
        account = result.account if profile.user_id else None
        valid = account and _matches(profile, account)
        rows.append({
            "profile": profile, "kind": profile._meta.model_name, "result": result,
            "account": account if valid else None, "can_issue": valid and _can_issue(account),
        })
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "accounts/portal_access.html", {
        "rows": rows, "page": page, "params": params.urlencode(), "student": student,
        "orphan_count": orphans.count() if admin else 0,
        "schools": schools, "school": school, "kind": kind, "q": query, "pending": pending, "admin": admin,
    })


@never_cache
@role_required(*SCHOOL_LEADERSHIP_ROLES)
@require_POST
@transaction.atomic
@sensitive_variables("temporary_password")
def issue_password(request, pk):
    if request.POST.get("confirm") != "yes":
        return HttpResponseBadRequest("Verify the recipient first.")
    account = get_object_or_404(
        User.objects.select_for_update().filter(school__in=_schools(request.user), role__in=["student", "parent"]),
        pk=pk,
    )
    model = Student if account.role == "student" else Guardian
    profile = get_object_or_404(_profiles(account.school, model), user=account)
    if not _matches(profile, account) or not _can_issue(account):
        return HttpResponseForbidden("This account is not eligible for a temporary password.")
    temporary_password = secrets.token_urlsafe(15)
    account.set_temporary_password(temporary_password)
    account.save(update_fields=["password", "must_change_password", "temporary_password_expires_at", "updated_at"])
    log_action(request.user, "update", account, f"Issued temporary portal access for user #{account.pk}.")
    notify_account(account, temporary=True)
    return render(request, "accounts/issued.html", {
        "account": account, "profile": profile, "temporary_password": temporary_password,
        "back": reverse("accounts:portal_access") + f"?school={account.school_id}&kind={profile._meta.model_name}",
    })


@sensitive_post_parameters()
@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def change_password(request):
    if not request.user.must_change_password:
        return redirect("dashboard:home")
    user = User.objects.select_for_update().get(pk=request.user.pk)
    if (user.password != request.user.password or not user.is_active or user.is_suspended
            or user.temporary_password_expired or not user.must_change_password):
        return redirect("accounts:logout")
    form = FirstPasswordForm(user, request.POST if request.method == "POST" else None)
    if form.is_valid():
        form.save(commit=False)
        user.must_change_password = False
        user.temporary_password_expires_at = None
        user.save(update_fields=["password", "must_change_password", "temporary_password_expires_at", "updated_at"])
        log_action(user, "update", user, "Completed required password change.")
        update_session_auth_hash(request, user)
        return redirect("dashboard:home")
    return render(request, "accounts/change_password.html", {"form": form})
