from django.utils import timezone

from apps.academics.models import HomeworkAssignment, Term, TimetableEntry
from apps.assessments.models import Assessment, ReportCard
from apps.students.models import Enrollment, Student


def student_context(user, year):
    context = {
        "student_portal": True,
        "workspace_title": "Student portal",
        "workspace_subtitle": "Your weekly timetable, homework and published results.",
    }
    learners = Student.objects.filter(user=user, school_id=user.school_id, status=Student.Status.ACTIVE)
    if user.campus_id:
        learners = learners.filter(campus_id=user.campus_id)
    student = learners.first()
    if not student:
        return context

    enrollment = student.enrollments.filter(
        academic_year=year, status=Enrollment.Status.ACTIVE,
        classroom__school_id=user.school_id, classroom__campus_id=student.campus_id,
        classroom__is_active=True,
    ).select_related("classroom").first()
    lessons = TimetableEntry.objects.none()
    homework = HomeworkAssignment.objects.none()
    if enrollment:
        scope = {
            "school_id": user.school_id, "classroom_id": enrollment.classroom_id,
            "term__academic_year": year, "term__status": Term.Status.ACTIVE,
        }
        lessons = TimetableEntry.objects.filter(**scope, is_active=True).select_related("subject")
        homework = HomeworkAssignment.objects.filter(
            **scope, status=HomeworkAssignment.Status.PUBLISHED, due_at__gte=timezone.now(),
        ).select_related("subject").order_by("due_at")

    scores = student.assessment_scores.filter(
        assessment__school_id=user.school_id, assessment__status=Assessment.Status.PUBLISHED,
    ).select_related("assessment__subject").order_by("-assessment__assessment_date", "-pk")
    reports = student.report_cards.filter(
        school_id=user.school_id, status=ReportCard.Status.PUBLISHED,
    ).select_related("term__academic_year").prefetch_related("subject_results__subject").order_by("-term__start_date")
    context.update(
        learner=student, enrollment=enrollment, lessons=lessons, homework=homework,
        scores=scores[:10], reports=reports[:3],
        metrics=[
            {"label": "Lessons this week", "value": len(lessons)},
            {"label": "Homework due", "value": len(homework)},
            {"label": "Published scores", "value": scores.count()},
            {"label": "Term reports", "value": reports.count()},
        ],
    )
    return context
