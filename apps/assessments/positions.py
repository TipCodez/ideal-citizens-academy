from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from apps.students.models import Enrollment

from .models import ReportCard


def set_positions(reports):
    """Rank one learner's reports in two queries, keeping class/year and term separate."""
    classes, terms = Q(), Q()
    eligible = []
    for report in reports:
        report.position = None
        if report.status != ReportCard.Status.PUBLISHED:
            continue
        classes |= Q(classroom_id=report.classroom_id, academic_year_id=report.term.academic_year_id,
                     student__school_id=report.school_id)
        terms |= Q(classroom_id=report.classroom_id, term_id=report.term_id, school_id=report.school_id,
                   student__school_id=report.school_id)
        eligible.append(report)
    if not eligible:
        return
    roster = defaultdict(set)
    for room, year, student in Enrollment.objects.filter(
        classes, status__in=["active", "completed"], student__status__in=["active", "graduated"],
    ).order_by().values_list("classroom_id", "academic_year_id", "student_id"):
        roster[room, year].add(student)

    incomplete = set()
    marks = defaultdict(lambda: defaultdict(list))
    for room, term, student, status, mark in ReportCard.objects.filter(terms).order_by().values_list(
        "classroom_id", "term_id", "student_id", "status", "subject_results__average_percentage",
    ):
        if status != ReportCard.Status.PUBLISHED or mark is None:
            incomplete.add((room, term))
        else:
            marks[room, term][student].append(mark)

    for report in eligible:
        key = (report.classroom_id, report.term_id)
        scores = marks[key]
        expected = roster[report.classroom_id, report.term.academic_year_id]
        if key in incomplete or report.student_id not in scores or not expected.issubset(scores):
            continue
        averages = {student: (sum(values) / len(values)).quantize(Decimal("0.01"))
                    for student, values in scores.items()}
        rank = 1 + sum(score > averages[report.student_id] for score in averages.values())
        report.position = f"{rank} of {len(averages)}"


def class_position(report):
    set_positions([report])
    return report.position
