from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.audit.utils import log_action
from apps.dashboard.homework import may_review
from apps.accounts.permissions import ACADEMIC_MANAGEMENT_ROLES, role_required

from .forms import AcademicYearForm, ClassRoomForm, EducationLevelForm, HomeworkAssignmentForm, SubjectForm, TeacherAssignmentForm, TermForm, TimetableEntryForm
from .models import AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, Subject, TeacherAssignment, Term, TimetableEntry


def _crud(request, model, form_cls, template, list_url, list_field="items", extra_ctx=None, pk=None, verb="", select_related=None):
    """Small shared helper for simple create/edit views to avoid repetition."""
    instance = get_object_or_404(model, pk=pk) if pk else None
    if request.method == "POST":
        form = form_cls(request.POST, instance=instance)
        if form.is_valid():
            obj = form.save()
            action = "update" if instance else "create"
            log_action(request.user, action, target=obj, description=f"{action.title()}d {model.__name__} {obj}.")
            messages.success(request, f"“{obj}” was saved.")
            return redirect(list_url)
    else:
        form = form_cls(instance=instance)
    ctx = {"form": form, "mode": "edit" if instance else "create", "object": instance}
    if extra_ctx:
        ctx.update(extra_ctx)
    return render(request, template, ctx)


# --- Academic Years -----------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def year_list(request):
    years = AcademicYear.objects.select_related("school").all()
    return render(request, "academics/year_list.html", {"years": years})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def year_create(request):
    return _crud(request, AcademicYear, AcademicYearForm, "academics/year_form.html", "academics:year_list")


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def year_edit(request, pk):
    return _crud(request, AcademicYear, AcademicYearForm, "academics/year_form.html", "academics:year_list", pk=pk)


# --- Terms ----------------------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def term_list(request):
    terms = Term.objects.select_related("academic_year", "academic_year__school").all()
    return render(request, "academics/term_list.html", {"terms": terms})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def term_create(request):
    return _crud(request, Term, TermForm, "academics/term_form.html", "academics:term_list")


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def term_edit(request, pk):
    return _crud(request, Term, TermForm, "academics/term_form.html", "academics:term_list", pk=pk)


# --- Education Levels -------------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def level_list(request):
    levels = EducationLevel.objects.select_related("school").all()
    return render(request, "academics/level_list.html", {"levels": levels})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def level_create(request):
    return _crud(request, EducationLevel, EducationLevelForm, "academics/level_form.html", "academics:level_list")


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def level_edit(request, pk):
    return _crud(request, EducationLevel, EducationLevelForm, "academics/level_form.html", "academics:level_list", pk=pk)


# --- Classrooms -------------------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def classroom_list(request):
    classrooms = ClassRoom.objects.select_related("school", "campus", "level", "class_teacher").all()
    return render(request, "academics/classroom_list.html", {"classrooms": classrooms})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def classroom_create(request):
    return _crud(request, ClassRoom, ClassRoomForm, "academics/classroom_form.html", "academics:classroom_list")


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def classroom_edit(request, pk):
    return _crud(request, ClassRoom, ClassRoomForm, "academics/classroom_form.html", "academics:classroom_list", pk=pk)


# --- Subjects -----------------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def subject_list(request):
    subjects = Subject.objects.select_related("school").prefetch_related("levels").all()
    return render(request, "academics/subject_list.html", {"subjects": subjects})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def subject_create(request):
    return _crud(request, Subject, SubjectForm, "academics/subject_form.html", "academics:subject_list")


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def subject_edit(request, pk):
    return _crud(request, Subject, SubjectForm, "academics/subject_form.html", "academics:subject_list", pk=pk)


# --- Teacher assignments --------------------------------------------------

@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def teacher_assignment_list(request):
    assignments = TeacherAssignment.objects.select_related(
        "school", "academic_year", "classroom", "subject", "teacher"
    )
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        assignments = assignments.filter(school_id=request.user.school_id)
    return render(request, "academics/teacher_assignment_list.html", {"assignments": assignments})


def _teacher_assignment_form(request, pk=None):
    if not (request.user.is_superuser or request.user.role in {"super_admin", "admin", "headteacher", "academic_officer"}):
        return HttpResponseForbidden("You do not have permission to manage teacher assignments.")
    assignments = TeacherAssignment.objects.all()
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        assignments = assignments.filter(school_id=request.user.school_id)
    assignment = get_object_or_404(assignments, pk=pk) if pk else None
    form = TeacherAssignmentForm(request.POST or None, instance=assignment, user=request.user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not assignment:
            obj.created_by = request.user
        obj.full_clean()
        obj.save()
        action = "update" if assignment else "create"
        log_action(request.user, action, obj, f"{action.title()}d teacher assignment {obj}.")
        messages.success(request, "Teacher assignment was saved.")
        return redirect("academics:teacher_assignment_list")
    return render(request, "academics/teacher_assignment_form.html", {"form": form, "assignment": assignment})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def teacher_assignment_create(request):
    return _teacher_assignment_form(request)


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
def teacher_assignment_edit(request, pk):
    return _teacher_assignment_form(request, pk)


# --- Timetable ------------------------------------------------------------

LEARNING_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "teacher", "class_teacher", "parent"}
TIMETABLE_MANAGERS = {"super_admin", "admin", "headteacher", "academic_officer"}


def _can_view_learning(request):
    return request.user.is_superuser or request.user.role in LEARNING_ROLES


def _can_manage_timetable(request):
    return request.user.is_superuser or request.user.role in TIMETABLE_MANAGERS


def _timetable_for(request):
    entries = TimetableEntry.objects.select_related("school", "campus", "term", "classroom", "subject", "teacher")
    if request.user.is_superuser or request.user.role == "super_admin":
        return entries
    entries = entries.filter(school_id=request.user.school_id)
    if request.user.role in {"teacher", "class_teacher"}:
        entries = entries.filter(Q(teacher=request.user) | Q(classroom__class_teacher=request.user)).distinct()
    elif request.user.role == "parent":
        entries = entries.filter(
            classroom__enrollments__status="active",
            classroom__enrollments__student__guardian_links__guardian__user=request.user,
            classroom__enrollments__student__guardian_links__receives_academic_updates=True,
        ).distinct()
    return entries


@login_required
def timetable_list(request):
    if not _can_view_learning(request):
        return HttpResponseForbidden("You do not have permission to view timetables.")
    entries = _timetable_for(request).filter(is_active=True)
    term_id = request.GET.get("term", "").strip()
    classroom_id = request.GET.get("classroom", "").strip()
    if term_id:
        entries = entries.filter(term_id=term_id)
    if classroom_id:
        entries = entries.filter(classroom_id=classroom_id)
    terms = Term.objects.select_related("academic_year")
    classrooms = ClassRoom.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        terms = terms.filter(academic_year__school_id=request.user.school_id)
        classrooms = classrooms.filter(school_id=request.user.school_id)
    schedule = [
        {"value": value, "label": label, "entries": entries.filter(weekday=value)}
        for value, label in TimetableEntry.Weekday.choices
    ]
    return render(
        request,
        "academics/timetable_list.html",
        {
            "schedule": schedule,
            "terms": terms,
            "classrooms": classrooms,
            "term_id": term_id,
            "classroom_id": classroom_id,
            "entry_count": entries.count(),
            "can_manage": _can_manage_timetable(request),
        },
    )


def _timetable_form(request, pk=None):
    if not _can_manage_timetable(request):
        return HttpResponseForbidden("You do not have permission to manage timetables.")
    entries = _timetable_for(request)
    entry = get_object_or_404(entries, pk=pk) if pk else None
    form = TimetableEntryForm(request.POST or None, instance=entry, user=request.user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not entry:
            obj.created_by = request.user
        obj.full_clean()
        obj.save()
        action = "update" if entry else "create"
        log_action(request.user, action, obj, f"{action.title()}d timetable lesson {obj}.")
        messages.success(request, "Timetable lesson was saved.")
        return redirect("academics:timetable_list")
    return render(request, "academics/timetable_form.html", {"form": form, "entry": entry})


@login_required
def timetable_create(request):
    return _timetable_form(request)


@login_required
def timetable_edit(request, pk):
    return _timetable_form(request, pk)


# --- Homework -------------------------------------------------------------

def _homework_for(request):
    assignments = HomeworkAssignment.objects.select_related("school", "term", "classroom", "subject", "teacher", "published_by")
    if request.user.is_superuser or request.user.role == "super_admin":
        return assignments
    assignments = assignments.filter(school_id=request.user.school_id)
    if request.user.role in {"teacher", "class_teacher"}:
        assignments = assignments.filter(teacher=request.user)
    elif request.user.role == "parent":
        assignments = assignments.filter(
            status=HomeworkAssignment.Status.PUBLISHED,
            classroom__enrollments__status="active",
            classroom__enrollments__student__guardian_links__guardian__user=request.user,
            classroom__enrollments__student__guardian_links__receives_academic_updates=True,
        ).distinct()
    return assignments


def _can_manage_homework(request, homework=None):
    if request.user.is_superuser or request.user.role in {"super_admin", "admin", "headteacher", "academic_officer"}:
        return True
    return request.user.role in {"teacher", "class_teacher"} and (homework is None or homework.teacher_id == request.user.id)


@login_required
def homework_list(request):
    if not _can_view_learning(request):
        return HttpResponseForbidden("You do not have permission to view homework.")
    assignments = _homework_for(request)
    status = request.GET.get("status", "").strip()
    classroom_id = request.GET.get("classroom", "").strip()
    if status:
        assignments = assignments.filter(status=status)
    if classroom_id:
        assignments = assignments.filter(classroom_id=classroom_id)
    classrooms = ClassRoom.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        classrooms = classrooms.filter(school_id=request.user.school_id)
    return render(
        request,
        "academics/homework_list.html",
        {
            "assignments": assignments,
            "status": status,
            "classroom_id": classroom_id,
            "classrooms": classrooms,
            "status_choices": HomeworkAssignment.Status.choices,
            "can_manage": _can_manage_homework(request),
        },
    )


@login_required
def homework_detail(request, pk):
    if not _can_view_learning(request):
        return HttpResponseForbidden("You do not have permission to view homework.")
    homework = get_object_or_404(_homework_for(request), pk=pk)
    return render(
        request,
        "academics/homework_detail.html",
        {"homework": homework, "can_manage": _can_manage_homework(request, homework),
         "can_review": may_review(request.user, homework)},
    )


def _homework_form(request, pk=None):
    homework = get_object_or_404(_homework_for(request), pk=pk) if pk else None
    if not _can_manage_homework(request, homework):
        return HttpResponseForbidden("You do not have permission to manage homework.")
    if homework and homework.status != HomeworkAssignment.Status.DRAFT:
        messages.warning(request, "Only draft homework can be edited.")
        return redirect("academics:homework_detail", pk=homework.pk)
    form = HomeworkAssignmentForm(request.POST or None, request.FILES or None, instance=homework, user=request.user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not homework:
            obj.created_by = request.user
        obj.full_clean()
        obj.save()
        action = "update" if homework else "create"
        log_action(request.user, action, obj, f"{action.title()}d homework {obj.title} for {obj.classroom.name}.")
        messages.success(request, "Homework was saved as a draft.")
        return redirect("academics:homework_detail", pk=obj.pk)
    return render(request, "academics/homework_form.html", {"form": form, "homework": homework})


@login_required
def homework_create(request):
    return _homework_form(request)


@login_required
def homework_edit(request, pk):
    return _homework_form(request, pk)


@login_required
def homework_publish(request, pk):
    if request.method != "POST":
        return HttpResponseForbidden("This action is not permitted.")
    homework = get_object_or_404(_homework_for(request), pk=pk)
    if not _can_manage_homework(request, homework):
        return HttpResponseForbidden("You do not have permission to publish this homework.")
    if homework.status != HomeworkAssignment.Status.DRAFT:
        messages.warning(request, "Only draft homework can be published.")
    else:
        homework.status = HomeworkAssignment.Status.PUBLISHED
        homework.published_by = request.user
        homework.published_at = timezone.now()
        homework.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        log_action(request.user, "approve", homework, f"Published homework {homework.title} for {homework.classroom.name}.")
        messages.success(request, "Homework was published.")
    return redirect("academics:homework_detail", pk=homework.pk)


@login_required
def homework_close(request, pk):
    if request.method != "POST":
        return HttpResponseForbidden("This action is not permitted.")
    homework = get_object_or_404(_homework_for(request), pk=pk)
    if not _can_manage_homework(request, homework):
        return HttpResponseForbidden("You do not have permission to close this homework.")
    if homework.status != HomeworkAssignment.Status.PUBLISHED:
        messages.warning(request, "Only published homework can be closed.")
    else:
        homework.status = HomeworkAssignment.Status.CLOSED
        homework.save(update_fields=["status", "updated_at"])
        log_action(request.user, "update", homework, f"Closed homework {homework.title}.")
        messages.success(request, "Homework was closed.")
    return redirect("academics:homework_detail", pk=homework.pk)
