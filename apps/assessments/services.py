from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q

from apps.academics.models import GradeScale
from apps.attendance.models import AttendanceRecord, AttendanceSession
from apps.students.models import Enrollment

from .models import Assessment, AssessmentScore, ReportCard, ReportSubjectResult


def _grade_for(scale, percentage):
    if not scale:
        return "", ""
    boundary_score = percentage.to_integral_value(rounding=ROUND_FLOOR)
    boundary = scale.boundaries.filter(
        min_score__lte=boundary_score, max_score__gte=boundary_score
    ).first()
    return (boundary.grade, boundary.remark) if boundary else ("", "")


@transaction.atomic
def generate_report_cards(*, term, classroom, actor):
    if term.academic_year.school_id != classroom.school_id:
        raise ValidationError("The term and class must belong to the same school.")

    assessments = list(
        Assessment.objects.filter(
            term=term, classroom=classroom, status=Assessment.Status.PUBLISHED
        ).select_related("subject", "grade_scale")
    )
    if not assessments:
        raise ValidationError("Publish at least one assessment for this class and term before preparing reports.")

    enrollments = list(
        Enrollment.objects.filter(
            academic_year=term.academic_year,
            classroom=classroom,
            status__in=[Enrollment.Status.ACTIVE, Enrollment.Status.COMPLETED],
            student__status__in=["active", "graduated"],
        ).select_related("student")
    )
    if not enrollments:
        raise ValidationError("This class has no eligible enrolments for the selected academic year.")

    student_ids = [item.student_id for item in enrollments]
    score_groups = defaultdict(list)
    assessment_by_id = {assessment.pk: assessment for assessment in assessments}
    scores = AssessmentScore.objects.filter(
        assessment_id__in=assessment_by_id,
        student_id__in=student_ids,
        score__isnull=False,
        is_absent=False,
    ).select_related("assessment")
    for item in scores:
        percentage = (item.score / item.assessment.max_score * Decimal("100")).quantize(Decimal("0.01"))
        score_groups[(item.student_id, item.assessment.subject_id)].append((percentage, item.assessment_id))

    attendance = {
        row["student_id"]: row
        for row in AttendanceRecord.objects.filter(
            student_id__in=student_ids,
            session__term=term,
            session__classroom=classroom,
            session__status__in=[AttendanceSession.Status.SUBMITTED, AttendanceSession.Status.LOCKED],
        ).values("student_id").annotate(
            total=Count("id"),
            present=Count("id", filter=Q(status=AttendanceRecord.Status.PRESENT)),
            absent=Count("id", filter=Q(status=AttendanceRecord.Status.ABSENT)),
            late=Count("id", filter=Q(status=AttendanceRecord.Status.LATE)),
            excused=Count("id", filter=Q(status=AttendanceRecord.Status.EXCUSED)),
        )
    }
    default_scale = GradeScale.objects.filter(school=classroom.school, is_default=True).first()

    created_count = updated_count = skipped_count = 0
    for enrollment in enrollments:
        card, created = ReportCard.objects.get_or_create(
            term=term,
            student=enrollment.student,
            defaults={
                "school": classroom.school,
                "classroom": classroom,
                "created_by": actor,
            },
        )
        if card.status == ReportCard.Status.PUBLISHED:
            skipped_count += 1
            continue

        attendance_row = attendance.get(enrollment.student_id, {})
        card.school = classroom.school
        card.classroom = classroom
        card.attendance_total = attendance_row.get("total", 0)
        card.attendance_present = attendance_row.get("present", 0)
        card.attendance_absent = attendance_row.get("absent", 0)
        card.attendance_late = attendance_row.get("late", 0)
        card.attendance_excused = attendance_row.get("excused", 0)
        card.full_clean()
        card.save()

        card.subject_results.all().delete()
        results = []
        for (student_id, subject_id), values in score_groups.items():
            if student_id != enrollment.student_id:
                continue
            average = (sum((value[0] for value in values), Decimal("0")) / len(values)).quantize(Decimal("0.01"))
            subject_assessments = [assessment_by_id[value[1]] for value in values]
            scale = default_scale or next((item.grade_scale for item in subject_assessments if item.grade_scale_id), None)
            grade, remark = _grade_for(scale, average)
            results.append(ReportSubjectResult(
                report_card=card,
                subject_id=subject_id,
                assessment_count=len(values),
                average_percentage=average,
                grade=grade,
                remark=remark,
                created_by=actor,
            ))
        ReportSubjectResult.objects.bulk_create(results)
        if created:
            created_count += 1
        else:
            updated_count += 1

    return created_count, updated_count, skipped_count
