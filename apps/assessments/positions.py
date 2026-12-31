from decimal import Decimal

from apps.students.models import Enrollment

from .models import ReportCard


def class_position(report):
    """Competition rank (1, 1, 3), using the same rounded average as the report."""
    if report.status != ReportCard.Status.PUBLISHED:
        return
    own_average = report.overall_average
    if own_average is None:
        return
    roster = Enrollment.objects.filter(
        classroom_id=report.classroom_id, academic_year_id=report.term.academic_year_id,
        status__in=["active", "completed"], student__school_id=report.school_id,
        student__status__in=["active", "graduated"],
    ).values_list("student_id", flat=True)
    expected = set(roster)
    cards = ReportCard.objects.filter(
        school_id=report.school_id, classroom_id=report.classroom_id, term_id=report.term_id,
        student__school_id=report.school_id,
    ).order_by().values_list("student_id", "status")
    for student_id, status in cards:
        if status != ReportCard.Status.PUBLISHED:
            return
        expected.add(student_id)
    rows = ReportCard.objects.filter(
        school_id=report.school_id, classroom_id=report.classroom_id, term_id=report.term_id,
        status=ReportCard.Status.PUBLISHED, student_id__in=expected,
    ).order_by().values_list("student_id", "subject_results__average_percentage")
    marks = {}
    for student_id, mark in rows:
        if mark is None:
            return
        marks.setdefault(student_id, []).append(mark)
    if expected != marks.keys() or report.student_id not in marks:
        return
    averages = [(sum(values) / len(values)).quantize(Decimal("0.01")) for values in marks.values()]
    rank = 1 + sum(score > own_average for score in averages)
    return f"{rank} of {len(averages)}"
