from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from apps.audit.utils import log_action
from apps.notifications.services import notify_family
from apps.accounts.permissions import ADMIN_ROLES, has_role
from apps.accounts.provisioning import provision_family

from .forms import EnrollmentForm, GuardianForm, NewGuardianForm, StudentForm, StudentGuardianForm
from .models import Guardian, Student, StudentGuardian


MANAGE_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "receptionist"}


def _school_queryset(request, queryset):
    if request.user.is_superuser or request.user.role == "super_admin":
        return queryset
    if request.user.school_id:
        queryset = queryset.filter(school_id=request.user.school_id)
        if request.user.role in {"teacher", "class_teacher"}:
            if queryset.model is Student:
                return queryset.filter(
                    Q(enrollments__status="active"),
                    Q(enrollments__classroom__class_teacher=request.user)
                    | Q(
                        enrollments__classroom__teacher_assignments__teacher=request.user,
                        enrollments__classroom__teacher_assignments__is_active=True,
                    ),
                ).distinct()
            if queryset.model is Guardian:
                return queryset.filter(
                    Q(student_links__student__enrollments__status="active"),
                    Q(student_links__student__enrollments__classroom__class_teacher=request.user)
                    | Q(
                        student_links__student__enrollments__classroom__teacher_assignments__teacher=request.user,
                        student_links__student__enrollments__classroom__teacher_assignments__is_active=True,
                    ),
                ).distinct()
        if request.user.role == "parent":
            if queryset.model is Student:
                return queryset.filter(guardian_links__guardian__user=request.user).distinct()
            if queryset.model is Guardian:
                return queryset.filter(user=request.user)
        if request.user.role not in MANAGE_ROLES and request.user.role not in {"teacher", "class_teacher", "parent"}:
            return queryset.none()
        return queryset
    return queryset.none()


def _can_manage(request):
    return request.user.is_superuser or request.user.role == "super_admin" or (
        request.user.school_id is not None and request.user.role in MANAGE_ROLES
    )


def _scope_form(request, form):
    if not (request.user.is_superuser or request.user.role == "super_admin") and request.user.school_id:
        if "school" in form.fields:
            form.fields["school"].queryset = form.fields["school"].queryset.filter(pk=request.user.school_id)
            form.fields["school"].initial = request.user.school_id
        if "campus" in form.fields:
            form.fields["campus"].queryset = form.fields["campus"].queryset.filter(school_id=request.user.school_id)
            if request.user.campus_id:
                form.fields["campus"].initial = request.user.campus_id
    return form


@login_required
def student_list(request):
    students = _school_queryset(
        request,
        Student.objects.select_related("school", "campus").prefetch_related("enrollments__classroom"),
    )
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    if query:
        students = students.filter(
            Q(admission_number__icontains=query)
            | Q(index_number__icontains=query)
            | Q(first_name__icontains=query)
            | Q(middle_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if status:
        students = students.filter(status=status)
    missing_guardian = _can_manage(request) and request.GET.get("guardian") == "missing"
    if missing_guardian:
        students = students.filter(guardian_links__isnull=True)
    return render(
        request,
        "students/student_list.html",
        {"students": students, "query": query, "status": status, "status_choices": Student.Status.choices,
         "can_manage": _can_manage(request), "missing_guardian": missing_guardian},
    )


@login_required
def student_detail(request, pk):
    links = StudentGuardian.objects.select_related("guardian")
    if request.user.role == "parent":
        links = links.filter(guardian__user=request.user)
    student = get_object_or_404(
        _school_queryset(
            request,
            Student.objects.select_related("school", "campus").prefetch_related(
                Prefetch("guardian_links", queryset=links), "enrollments__academic_year", "enrollments__classroom", "emergency_contacts"
            ),
        ),
        pk=pk,
    )
    return render(request, "students/student_detail.html", {
        "student": student, "can_manage": _can_manage(request),
        "can_issue": has_role(request.user, *ADMIN_ROLES, "headteacher"),
    })


def _guardian_intake(request, school, student=None):
    data = request.POST if request.method == "POST" else None
    guardians = _school_queryset(request, Guardian.objects.select_related("school"))
    if school:
        guardians = guardians.filter(school=school)
    link_form = StudentGuardianForm(data, student=student, guardians=guardians)
    use_existing = bool(data and data.get("guardian"))
    contact_form = NewGuardianForm(
        None if use_existing else data, prefix="guardian", instance=Guardian(school=school),
        use_required_attribute=False,
    )
    return {"link_form": link_form, "contact_form": contact_form}


def _valid_intake(link_form, contact_form):
    link_valid = link_form.is_valid()
    contact_valid = not contact_form.is_bound or contact_form.is_valid()
    return link_valid and contact_valid


def _save_guardian(student, actor, link_form, contact_form):
    link = link_form.save(commit=False)
    if not link.guardian_id:
        guardian = contact_form.save(commit=False)
        guardian.created_by = actor
        guardian.save()
        log_action(actor, "create", guardian, "Created guardian during student registration.")
        link.guardian = guardian
    link.student = student
    link.created_by = actor
    link.is_primary = link.is_primary or not student.guardian_links.exists()
    link.full_clean()
    if link.is_primary:
        student.guardian_links.filter(is_primary=True).update(is_primary=False)
    link.save()
    log_action(actor, "create", link, f"Linked guardian to student {student.admission_number}.")


@transaction.atomic
def _student_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage student records.")
    students = Student.objects.select_for_update() if request.method == "POST" else Student.objects.all()
    student = get_object_or_404(_school_queryset(request, students), pk=pk) if pk else None
    was_active = student and student.status == Student.Status.ACTIVE
    form = StudentForm(
        request.POST if request.method == "POST" else None, request.FILES or None, instance=student,
        link_account=has_role(request.user, *ADMIN_ROLES),
    )
    _scope_form(request, form)
    if student:
        form.fields["school"].disabled = True
    valid = form.is_valid()
    intake = {}
    if student is None:
        school = form.cleaned_data.get("school") if form.is_bound else None
        intake = _guardian_intake(request, school)
        if form.is_bound:
            valid = _valid_intake(**intake) and valid
    if valid:
        obj = form.save(commit=False)
        if not student:
            obj.created_by = request.user
        obj.save()
        if not student:
            _save_guardian(obj, request.user, **intake)
        if not was_active and obj.status == Student.Status.ACTIVE:
            email = form.cleaned_data.get("recovery_email")
            results = provision_family(obj, request.user, student_email=email or "")
            notify_family("admission", obj, obj.pk)
            if email and results[0].action != "create":
                messages.warning(request, "Existing or unmatched login: verify the student email in Users & Roles.")
        elif form.cleaned_data.get("recovery_email"):
            messages.warning(request, "No active student login yet. Add the email in Users & Roles after activation.")
        action = "update" if student else "create"
        log_action(request.user, action, obj, f"{action.title()}d student {obj.full_name} ({obj.admission_number}).")
        messages.success(request, f"Student record for {obj.full_name} was saved.")
        return redirect("students:student_detail", pk=obj.pk)
    return render(request, "students/student_form.html", {
        "form": form, "student": student, "mode": "edit" if student else "create", **intake,
    })


@login_required
def student_create(request):
    return _student_form(request)


@login_required
def student_edit(request, pk):
    return _student_form(request, pk)


@login_required
def guardian_list(request):
    visible_students = _school_queryset(request, Student.objects.all())
    links = StudentGuardian.objects.filter(student__in=visible_students).select_related("student")
    guardians = _school_queryset(request, Guardian.objects.select_related("school")).prefetch_related(
        Prefetch("student_links", queryset=links, to_attr="visible_links")
    )
    query = request.GET.get("q", "").strip()
    if query:
        guardians = guardians.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(phone__icontains=query) | Q(email__icontains=query)
        )
    return render(request, "students/guardian_list.html", {"guardians": guardians, "query": query, "can_manage": _can_manage(request)})


@transaction.atomic
def _guardian_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage guardian records.")
    guardians = Guardian.objects.select_for_update() if request.method == "POST" else Guardian.objects.all()
    guardian = get_object_or_404(_school_queryset(request, guardians), pk=pk) if pk else None
    form = GuardianForm(request.POST or None, instance=guardian, link_account=has_role(request.user, *ADMIN_ROLES))
    _scope_form(request, form)
    if guardian:
        form.fields["school"].disabled = True
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not guardian:
            obj.created_by = request.user
        obj.save()
        action = "update" if guardian else "create"
        log_action(request.user, action, obj, f"{action.title()}d guardian {obj}.")
        messages.success(request, f"Guardian {obj} was saved.")
        return redirect("students:guardian_list")
    return render(request, "students/guardian_form.html", {"form": form, "guardian": guardian, "mode": "edit" if guardian else "create"})


@login_required
def guardian_create(request):
    return _guardian_form(request)


@login_required
def guardian_edit(request, pk):
    return _guardian_form(request, pk)


@login_required
@transaction.atomic
def guardian_link(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to link guardians.")
    student = get_object_or_404(_school_queryset(request, Student.objects.select_for_update()), pk=pk)
    intake = _guardian_intake(request, student.school, student)
    if request.method == "POST" and _valid_intake(**intake):
        _save_guardian(student, request.user, **intake)
        provision_family(student, request.user)
        messages.success(request, f"Guardian linked to {student.full_name}.")
        return redirect("students:student_detail", pk=student.pk)
    return render(request, "students/guardian_link_form.html", {"student": student, **intake})


@login_required
@transaction.atomic
def enrollment_create(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to enrol students.")
    student = get_object_or_404(_school_queryset(request, Student.objects.all()), pk=pk)
    form = EnrollmentForm(request.POST or None, student=student)
    if request.method == "POST" and form.is_valid():
        enrollment = form.save(commit=False)
        enrollment.student = student
        enrollment.created_by = request.user
        enrollment.full_clean()
        enrollment.save()
        provision_family(student, request.user)
        log_action(request.user, "create", enrollment, f"Enrolled {student.full_name} in {enrollment.classroom}.")
        messages.success(request, f"{student.full_name} was enrolled in {enrollment.classroom}.")
        return redirect("students:student_detail", pk=student.pk)
    return render(request, "students/enrollment_form.html", {"form": form, "student": student})
