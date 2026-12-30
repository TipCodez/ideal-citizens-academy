from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from apps.audit.utils import log_action
from apps.accounts.permissions import ADMIN_ROLES, has_role

from .forms import EnrollmentForm, GuardianForm, StudentForm, StudentGuardianForm
from .models import Guardian, Student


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
    return request.user.is_superuser or request.user.role in MANAGE_ROLES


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
            | Q(first_name__icontains=query)
            | Q(middle_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if status:
        students = students.filter(status=status)
    return render(
        request,
        "students/student_list.html",
        {"students": students, "query": query, "status": status, "status_choices": Student.Status.choices, "can_manage": _can_manage(request)},
    )


@login_required
def student_detail(request, pk):
    student = get_object_or_404(
        _school_queryset(
            request,
            Student.objects.select_related("school", "campus").prefetch_related(
                "guardian_links__guardian", "enrollments__academic_year", "enrollments__classroom", "emergency_contacts"
            ),
        ),
        pk=pk,
    )
    return render(request, "students/student_detail.html", {"student": student, "can_manage": _can_manage(request)})


def _student_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage student records.")
    student = get_object_or_404(_school_queryset(request, Student.objects.all()), pk=pk) if pk else None
    form = StudentForm(
        request.POST or None, request.FILES or None, instance=student,
        link_account=has_role(request.user, *ADMIN_ROLES),
    )
    _scope_form(request, form)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not student:
            obj.created_by = request.user
        obj.save()
        action = "update" if student else "create"
        log_action(request.user, action, obj, f"{action.title()}d student {obj.full_name} ({obj.admission_number}).")
        messages.success(request, f"Student record for {obj.full_name} was saved.")
        return redirect("students:student_detail", pk=obj.pk)
    return render(request, "students/student_form.html", {"form": form, "student": student, "mode": "edit" if student else "create"})


@login_required
def student_create(request):
    return _student_form(request)


@login_required
def student_edit(request, pk):
    return _student_form(request, pk)


@login_required
def guardian_list(request):
    guardians = _school_queryset(request, Guardian.objects.select_related("school").prefetch_related("student_links"))
    query = request.GET.get("q", "").strip()
    if query:
        guardians = guardians.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(phone__icontains=query) | Q(email__icontains=query)
        )
    return render(request, "students/guardian_list.html", {"guardians": guardians, "query": query, "can_manage": _can_manage(request)})


def _guardian_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage guardian records.")
    guardian = get_object_or_404(_school_queryset(request, Guardian.objects.all()), pk=pk) if pk else None
    form = GuardianForm(request.POST or None, instance=guardian)
    _scope_form(request, form)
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
    student = get_object_or_404(_school_queryset(request, Student.objects.all()), pk=pk)
    form = StudentGuardianForm(request.POST or None, student=student)
    if request.method == "POST" and form.is_valid():
        link = form.save(commit=False)
        link.student = student
        link.created_by = request.user
        link.full_clean()
        if link.is_primary:
            student.guardian_links.update(is_primary=False)
        link.save()
        log_action(request.user, "create", link, f"Linked guardian {link.guardian} to student {student.full_name}.")
        messages.success(request, f"{link.guardian} was linked to {student.full_name}.")
        return redirect("students:student_detail", pk=student.pk)
    return render(request, "students/guardian_link_form.html", {"form": form, "student": student})


@login_required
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
        log_action(request.user, "create", enrollment, f"Enrolled {student.full_name} in {enrollment.classroom}.")
        messages.success(request, f"{student.full_name} was enrolled in {enrollment.classroom}.")
        return redirect("students:student_detail", pk=student.pk)
    return render(request, "students/enrollment_form.html", {"form": form, "student": student})
