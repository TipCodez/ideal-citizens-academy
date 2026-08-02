import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.audit.utils import log_action
from apps.students.models import Enrollment

from .forms import AttendanceSessionForm
from .models import AttendanceRecord, AttendanceSession


ATTENDANCE_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "teacher", "class_teacher", "receptionist"}
MARK_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "teacher", "class_teacher"}
LOCK_ROLES = {"super_admin", "admin", "headteacher", "academic_officer"}


def _can_use_attendance(request):
    return request.user.is_superuser or request.user.role in ATTENDANCE_ROLES


def _can_mark(request):
    return request.user.is_superuser or request.user.role in MARK_ROLES


def _can_lock(request):
    return request.user.is_superuser or request.user.role in LOCK_ROLES


def _sessions_for(request):
    sessions = AttendanceSession.objects.select_related("school", "campus", "term", "classroom", "submitted_by")
    if request.user.is_superuser or request.user.role == "super_admin":
        return sessions
    sessions = sessions.filter(school_id=request.user.school_id)
    if request.user.role in {"teacher", "class_teacher"}:
        sessions = sessions.filter(
            Q(classroom__class_teacher=request.user)
            | Q(
                classroom__teacher_assignments__teacher=request.user,
                classroom__teacher_assignments__academic_year=F("term__academic_year"),
                classroom__teacher_assignments__is_active=True,
            )
        ).distinct()
    return sessions


@login_required
def session_list(request):
    if not _can_use_attendance(request):
        return HttpResponseForbidden("You do not have permission to view attendance.")
    sessions = _sessions_for(request)
    date_value = request.GET.get("date", "").strip()
    status = request.GET.get("status", "").strip()
    if date_value:
        sessions = sessions.filter(date=date_value)
    if status:
        sessions = sessions.filter(status=status)
    return render(
        request,
        "attendance/session_list.html",
        {
            "sessions": sessions,
            "date_value": date_value,
            "status": status,
            "status_choices": AttendanceSession.Status.choices,
            "can_mark": _can_mark(request),
        },
    )


@login_required
@transaction.atomic
def session_create(request):
    if not _can_mark(request):
        return HttpResponseForbidden("You do not have permission to create attendance registers.")
    form = AttendanceSessionForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        session = form.save(commit=False)
        session.created_by = request.user
        session.full_clean()
        enrollments = Enrollment.objects.filter(
            classroom=session.classroom,
            academic_year=session.term.academic_year,
            status=Enrollment.Status.ACTIVE,
            student__status="active",
        ).select_related("student")
        if not enrollments.exists():
            form.add_error("classroom", "This class has no active enrolments for the selected academic year.")
        else:
            session.save()
            AttendanceRecord.objects.bulk_create(
                [AttendanceRecord(session=session, student=item.student, created_by=request.user) for item in enrollments]
            )
            log_action(request.user, "create", session, f"Created attendance register for {session}.")
            messages.success(request, f"Register created for {session.classroom.name} with {session.records.count()} learners.")
            return redirect("attendance:register", pk=session.pk)
    return render(request, "attendance/session_form.html", {"form": form})


def _register_context(request, session):
    records = session.records.select_related("student").all()
    return {
        "session": session,
        "records": records,
        "status_choices": AttendanceRecord.Status.choices,
        "can_edit": _can_mark(request) and session.status == AttendanceSession.Status.DRAFT,
        "can_lock": _can_lock(request),
        "counts": {
            "present": records.filter(status=AttendanceRecord.Status.PRESENT).count(),
            "absent": records.filter(status=AttendanceRecord.Status.ABSENT).count(),
            "late": records.filter(status=AttendanceRecord.Status.LATE).count(),
            "excused": records.filter(status=AttendanceRecord.Status.EXCUSED).count(),
            "unmarked": records.filter(status=AttendanceRecord.Status.UNMARKED).count(),
        },
    }


@login_required
@transaction.atomic
def register(request, pk):
    if not _can_use_attendance(request):
        return HttpResponseForbidden("You do not have permission to view attendance.")
    session = get_object_or_404(_sessions_for(request), pk=pk)
    if request.method == "POST":
        if not _can_mark(request) or session.status != AttendanceSession.Status.DRAFT:
            return HttpResponseForbidden("This register is no longer editable.")
        records = list(session.records.select_related("student"))
        allowed = {value for value, _ in AttendanceRecord.Status.choices}
        updates = []
        errors = []
        now = timezone.now()
        for record in records:
            status = request.POST.get(f"status_{record.pk}", record.status)
            arrival_value = request.POST.get(f"arrival_{record.pk}", "").strip()
            note = request.POST.get(f"note_{record.pk}", "").strip()
            if status not in allowed:
                errors.append(f"Invalid status for {record.student.full_name}.")
                continue
            arrival_time = None
            if arrival_value:
                try:
                    arrival_time = datetime.time.fromisoformat(arrival_value)
                except ValueError:
                    errors.append(f"Invalid arrival time for {record.student.full_name}.")
                    continue
            if status == AttendanceRecord.Status.LATE and not arrival_time:
                errors.append(f"Arrival time is required for {record.student.full_name} when marked late.")
                continue
            record.status = status
            record.arrival_time = arrival_time if status == AttendanceRecord.Status.LATE else None
            record.note = note[:255]
            record.marked_by = request.user if status != AttendanceRecord.Status.UNMARKED else None
            record.marked_at = now if status != AttendanceRecord.Status.UNMARKED else None
            record.updated_at = now
            updates.append(record)
        if errors:
            messages.error(request, errors[0] if len(errors) == 1 else f"{errors[0]} There are {len(errors)} errors in the register.")
        else:
            AttendanceRecord.objects.bulk_update(
                updates, ["status", "arrival_time", "note", "marked_by", "marked_at", "updated_at"]
            )
            log_action(request.user, "update", session, f"Updated attendance register for {session}.")
            messages.success(request, "Attendance marks were saved.")
            return redirect("attendance:register", pk=session.pk)
    return render(request, "attendance/register.html", _register_context(request, session))


@login_required
def session_submit(request, pk):
    if request.method != "POST" or not _can_mark(request):
        return HttpResponseForbidden("This action is not permitted.")
    session = get_object_or_404(_sessions_for(request), pk=pk)
    if session.status != AttendanceSession.Status.DRAFT:
        messages.warning(request, "Only draft registers can be submitted.")
    elif not session.records.exists():
        messages.error(request, "The register has no learners.")
    elif session.records.filter(status=AttendanceRecord.Status.UNMARKED).exists():
        messages.error(request, "Mark every learner before submitting the register.")
    else:
        session.status = AttendanceSession.Status.SUBMITTED
        session.submitted_by = request.user
        session.submitted_at = timezone.now()
        session.save(update_fields=["status", "submitted_by", "submitted_at", "updated_at"])
        log_action(request.user, "approve", session, f"Submitted attendance register for {session}.")
        messages.success(request, "Attendance register submitted successfully.")
    return redirect("attendance:register", pk=session.pk)


@login_required
def session_lock(request, pk):
    if request.method != "POST" or not _can_lock(request):
        return HttpResponseForbidden("Only authorised academic leadership can lock registers.")
    session = get_object_or_404(_sessions_for(request), pk=pk)
    if session.status != AttendanceSession.Status.SUBMITTED:
        messages.warning(request, "Only submitted registers can be locked.")
    else:
        session.status = AttendanceSession.Status.LOCKED
        session.save(update_fields=["status", "updated_at"])
        log_action(request.user, "approve", session, f"Locked attendance register for {session}.")
        messages.success(request, "Attendance register is now locked.")
    return redirect("attendance:register", pk=session.pk)


@login_required
def absence_report(request):
    if not _can_use_attendance(request):
        return HttpResponseForbidden("You do not have permission to view attendance reports.")
    sessions = _sessions_for(request)
    records = AttendanceRecord.objects.filter(
        session__in=sessions, status=AttendanceRecord.Status.ABSENT
    ).select_related("student", "session", "session__classroom", "marked_by")
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    if date_from:
        records = records.filter(session__date__gte=date_from)
    if date_to:
        records = records.filter(session__date__lte=date_to)
    return render(
        request,
        "attendance/absence_report.html",
        {"records": records, "date_from": date_from, "date_to": date_to},
    )
