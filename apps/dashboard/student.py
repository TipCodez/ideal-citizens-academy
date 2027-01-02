from django.db.models import Exists, OuterRef, Prefetch
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from apps.assessments.models import Assessment, ReportCard, ReportSubjectResult
from apps.assessments.positions import set_positions
from apps.students.models import Enrollment, Student, StudentPortrait

from . import learning


def linked_students(user):
    if user.role != "student" or not user.is_active or user.is_suspended:
        return Student.objects.none()
    learners = Student.objects.filter(
        user=user, school_id=user.school_id, school__is_active=True, campus__school_id=user.school_id,
        portal_link_blocked=False, status=Student.Status.ACTIVE,
    ).select_related("campus", "school").annotate(
        has_portrait=Exists(StudentPortrait.objects.filter(student_id=OuterRef("pk")))
    )
    if user.campus_id:
        learners = learners.filter(campus_id=user.campus_id)
    return learners


def portal_learner(user, *, lock=False):
    """Only student accounts get the recovery screen. Never relax record scope."""
    if user.role != "student":
        raise Http404
    students = linked_students(user)
    if lock:
        students = students.select_for_update(of=("self",))
    return students.first()


def account_only(request):
    return render(request, "accounts/profile.html", {
        "profile_user": request.user, "access_pending": True,
    })


def current_class(student):
    return student.enrollments.filter(
        academic_year__school_id=student.school_id, academic_year__status="active",
        status=Enrollment.Status.ACTIVE, classroom__school_id=student.school_id,
        classroom__campus_id=student.campus_id, classroom__is_active=True,
    ).select_related("classroom", "academic_year").first()


def published_results(student):
    scores = student.assessment_scores.filter(
        assessment__school_id=student.school_id, assessment__status=Assessment.Status.PUBLISHED,
    ).select_related(
        "assessment__subject", "assessment__grade_scale", "assessment__term__academic_year"
    ).order_by("-assessment__assessment_date", "-pk")
    reports = student.report_cards.filter(
        school_id=student.school_id, status=ReportCard.Status.PUBLISHED,
        classroom__school_id=student.school_id, term__academic_year__school_id=student.school_id,
    ).select_related("term__academic_year", "classroom").prefetch_related(
        Prefetch("subject_results", queryset=ReportSubjectResult.objects.filter(
            subject__school_id=student.school_id,
        ).select_related("subject"))
    ).order_by("-term__start_date", "-pk")
    return scores, reports


def student_context(user, year):
    context = {
        "student_portal": True,
        "workspace_title": "Student portal",
        "workspace_subtitle": "Your weekly timetable, homework and published results.",
    }
    student = portal_learner(user)
    if not student:
        context.update(access_pending=True, workspace_subtitle="Check access to your student record.")
        return context

    enrollment = current_class(student)
    lessons = list(learning.lessons_for(enrollment))
    homework = []
    if enrollment:
        now = timezone.now()
        jobs = learning.assignments(student).filter(
            term__academic_year=enrollment.academic_year, term__status="active", status="published",
        ).order_by("due_at")
        homework = [task for task in jobs if learning.needs_work(task, now)]

    scores, reports = published_results(student)
    recent = list(reports[:3])
    set_positions(recent)
    latest = recent[0] if recent else None
    rate = learning.summary(learning.attendance(student).filter(session__term__status="active",
                                                                 session__term__academic_year=year))["rate"]
    events = learning.notices(student).filter(event_at__gte=timezone.now()).order_by("event_at")
    alerts = learning.inbox(student)
    context.update(
        learner=student, enrollment=enrollment, lessons=lessons, homework=homework,
        daily=learning.day_plan(lessons), today=timezone.localdate(), events=events[:3],
        notices=learning.notices(student).filter(kind="announcement")[:3],
        upcoming=learning.programme(student).filter(ends__gt=timezone.now())[:4],
        unread=sum(not row["read"] for row in alerts), latest=latest,
        scores=scores[:10], reports=recent,
        metrics=[
            {"label": "Term attendance", "value": rate},
            {"label": "Homework due", "value": len(homework)},
            {"label": "Last report average", "value": f"{latest.overall_average}%" if latest and latest.overall_average is not None else "—"},
            {"label": "Class position", "value": latest.position or "Pending" if latest else "—"},
        ],
    )
    return context
