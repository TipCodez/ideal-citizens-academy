from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import ClassRoom, Subject, Term
from apps.audit.utils import log_action
from apps.notifications.services import notify_assessment, notify_family
from apps.students.models import Enrollment

from .forms import AssessmentForm, ReportBatchForm, ReportCommentForm
from .models import Assessment, AssessmentScore, ReportCard
from .positions import class_position
from .services import generate_report_cards


ASSESSMENT_ROLES = {
    "super_admin", "admin", "headteacher", "academic_officer", "teacher", "class_teacher", "parent"
}
ASSESSMENT_MANAGERS = {"super_admin", "admin", "headteacher", "academic_officer"}


def _can_view(request):
    return request.user.is_superuser or request.user.role in ASSESSMENT_ROLES


def _can_manage(request, assessment=None):
    if request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS:
        return True
    return request.user.role in {"teacher", "class_teacher"} and (
        assessment is None or assessment.teacher_id == request.user.id
    )


def _assessments_for(request):
    assessments = Assessment.objects.select_related(
        "school", "term", "term__academic_year", "classroom", "subject", "teacher", "grade_scale", "published_by"
    )
    if request.user.is_superuser or request.user.role == "super_admin":
        return assessments
    assessments = assessments.filter(school_id=request.user.school_id)
    if request.user.role in {"teacher", "class_teacher"}:
        assessments = assessments.filter(teacher=request.user)
    elif request.user.role == "parent":
        assessments = assessments.filter(
            status=Assessment.Status.PUBLISHED,
            scores__student__guardian_links__guardian__user=request.user,
            scores__student__guardian_links__receives_academic_updates=True,
        ).distinct()
    return assessments


def _sync_scores(assessment, actor):
    student_ids = Enrollment.objects.filter(
        classroom=assessment.classroom,
        academic_year=assessment.term.academic_year,
        status=Enrollment.Status.ACTIVE,
        student__status="active",
    ).values_list("student_id", flat=True)
    existing = set(assessment.scores.filter(student_id__in=student_ids).values_list("student_id", flat=True))
    AssessmentScore.objects.bulk_create(
        [
            AssessmentScore(assessment=assessment, student_id=student_id, created_by=actor)
            for student_id in student_ids
            if student_id not in existing
        ]
    )


@login_required
def assessment_list(request):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view assessments.")
    assessments = _assessments_for(request)
    term_id = request.GET.get("term", "").strip()
    classroom_id = request.GET.get("classroom", "").strip()
    subject_id = request.GET.get("subject", "").strip()
    status = request.GET.get("status", "").strip()
    if term_id:
        assessments = assessments.filter(term_id=term_id)
    if classroom_id:
        assessments = assessments.filter(classroom_id=classroom_id)
    if subject_id:
        assessments = assessments.filter(subject_id=subject_id)
    if status:
        assessments = assessments.filter(status=status)

    terms = Term.objects.select_related("academic_year")
    classrooms = ClassRoom.objects.filter(is_active=True)
    subjects = Subject.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        terms = terms.filter(academic_year__school_id=request.user.school_id)
        classrooms = classrooms.filter(school_id=request.user.school_id)
        subjects = subjects.filter(school_id=request.user.school_id)

    return render(request, "assessments/assessment_list.html", {
        "assessments": assessments,
        "terms": terms,
        "classrooms": classrooms,
        "subjects": subjects,
        "term_id": term_id,
        "classroom_id": classroom_id,
        "subject_id": subject_id,
        "status": status,
        "status_choices": Assessment.Status.choices,
        "can_manage": _can_manage(request),
    })


@login_required
@transaction.atomic
def assessment_create(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to create assessments.")
    form = AssessmentForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        assessment = form.save(commit=False)
        assessment.created_by = request.user
        assessment.full_clean()
        assessment.save()
        _sync_scores(assessment, request.user)
        log_action(request.user, "create", assessment, f"Created assessment {assessment}.")
        messages.success(request, f"Assessment created with {assessment.scores.count()} learner score rows.")
        return redirect("assessments:score_entry", pk=assessment.pk)
    return render(request, "assessments/assessment_form.html", {"form": form})


@login_required
@transaction.atomic
def assessment_edit(request, pk):
    assessment = get_object_or_404(_assessments_for(request), pk=pk)
    if not _can_manage(request, assessment):
        return HttpResponseForbidden("You do not have permission to edit this assessment.")
    if assessment.status != Assessment.Status.DRAFT:
        messages.warning(request, "Published assessments must be reopened before editing.")
        return redirect("assessments:assessment_detail", pk=assessment.pk)
    form = AssessmentForm(request.POST or None, instance=assessment, user=request.user)
    if request.method == "POST" and form.is_valid():
        assessment = form.save(commit=False)
        assessment.full_clean()
        assessment.save()
        _sync_scores(assessment, request.user)
        log_action(request.user, "update", assessment, f"Updated assessment {assessment}.")
        messages.success(request, "Assessment details were updated.")
        return redirect("assessments:assessment_detail", pk=assessment.pk)
    return render(request, "assessments/assessment_form.html", {"form": form, "assessment": assessment})


@login_required
def assessment_detail(request, pk):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view assessments.")
    assessment = get_object_or_404(_assessments_for(request), pk=pk)
    scores = assessment.scores.select_related("student", "entered_by")
    if request.user.role == "parent" and not request.user.is_superuser:
        scores = scores.filter(
            student__guardian_links__guardian__user=request.user,
            student__guardian_links__receives_academic_updates=True,
        ).distinct()
    graded = scores.filter(score__isnull=False, is_absent=False)
    average_score = graded.aggregate(value=Avg("score"))["value"]
    average_percentage = None
    if average_score is not None and assessment.max_score:
        average_percentage = (average_score / assessment.max_score * Decimal("100")).quantize(Decimal("0.01"))
    return render(request, "assessments/assessment_detail.html", {
        "assessment": assessment,
        "scores": scores,
        "can_manage": _can_manage(request, assessment),
        "can_reopen": request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS,
        "counts": {
            "total": scores.count(),
            "graded": graded.count(),
            "absent": scores.filter(is_absent=True).count(),
            "pending": scores.filter(score__isnull=True, is_absent=False).count(),
        },
        "average_percentage": average_percentage,
    })


@login_required
@transaction.atomic
def score_entry(request, pk):
    assessment = get_object_or_404(_assessments_for(request), pk=pk)
    if not _can_manage(request, assessment):
        return HttpResponseForbidden("You do not have permission to enter these scores.")
    if assessment.status != Assessment.Status.DRAFT:
        messages.warning(request, "Published scores are read-only. Reopen the assessment to make corrections.")
        return redirect("assessments:assessment_detail", pk=assessment.pk)

    _sync_scores(assessment, request.user)
    scores = list(assessment.scores.select_related("student"))
    if request.method == "POST":
        errors = []
        now = timezone.now()
        for item in scores:
            raw_score = request.POST.get(f"score_{item.pk}", "").strip()
            is_absent = request.POST.get(f"absent_{item.pk}") == "on"
            comment = request.POST.get(f"comment_{item.pk}", "").strip()[:255]
            score = None
            if raw_score and not is_absent:
                try:
                    score = Decimal(raw_score)
                except InvalidOperation:
                    errors.append(f"Enter a valid score for {item.student.full_name}.")
                    continue
            item.score = score
            item.is_absent = is_absent
            item.comment = comment
            item.entered_by = request.user if score is not None or is_absent or comment else None
            item.updated_at = now
            try:
                item.full_clean()
            except ValidationError as exc:
                detail = getattr(exc, "message_dict", None)
                message = next(iter(detail.values()))[0] if detail else str(exc)
                errors.append(f"{item.student.full_name}: {message}")
        if errors:
            messages.error(request, errors[0] if len(errors) == 1 else f"{errors[0]} There are {len(errors)} errors.")
        else:
            AssessmentScore.objects.bulk_update(
                scores, ["score", "is_absent", "comment", "entered_by", "updated_at"]
            )
            log_action(request.user, "update", assessment, f"Updated scores for {assessment}.")
            messages.success(request, "Scores were saved.")
            return redirect("assessments:assessment_detail", pk=assessment.pk)
    return render(request, "assessments/score_entry.html", {"assessment": assessment, "scores": scores})


@login_required
@transaction.atomic
def assessment_publish(request, pk):
    if request.method != "POST" or not _can_manage(request):
        return HttpResponseForbidden("This action is not permitted.")
    assessment = get_object_or_404(_assessments_for(request).select_for_update(of=("self",)), pk=pk)
    if not _can_manage(request, assessment):
        return HttpResponseForbidden("You do not have permission to publish this assessment.")
    _sync_scores(assessment, request.user)
    if assessment.status != Assessment.Status.DRAFT:
        messages.warning(request, "This assessment is already published.")
    elif not assessment.scores.exists():
        messages.error(request, "This assessment has no enrolled learners.")
    elif assessment.scores.filter(score__isnull=True, is_absent=False).exists():
        messages.error(request, "Enter a score or mark every learner absent before publishing.")
    else:
        assessment.status = Assessment.Status.PUBLISHED
        assessment.published_by = request.user
        assessment.published_at = timezone.now()
        assessment.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        log_action(request.user, "approve", assessment, f"Published assessment results for {assessment}.")
        notify_assessment(assessment)
        messages.success(request, "Assessment results were published.")
    return redirect("assessments:assessment_detail", pk=assessment.pk)


@login_required
def assessment_reopen(request, pk):
    if request.method != "POST" or not (request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS):
        return HttpResponseForbidden("Only academic leadership can reopen published results.")
    assessment = get_object_or_404(_assessments_for(request), pk=pk)
    if assessment.status != Assessment.Status.PUBLISHED:
        messages.warning(request, "Only published assessments can be reopened.")
    else:
        assessment.status = Assessment.Status.DRAFT
        assessment.published_by = None
        assessment.published_at = None
        assessment.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        log_action(request.user, "update", assessment, f"Reopened assessment results for {assessment}.")
        messages.success(request, "Assessment reopened for corrections. Publish it again when complete.")
    return redirect("assessments:assessment_detail", pk=assessment.pk)


# --- Term report cards ----------------------------------------------------

def _reports_for(request):
    reports = ReportCard.objects.select_related(
        "school", "term", "term__academic_year", "classroom", "classroom__class_teacher", "student", "published_by"
    ).prefetch_related("subject_results")
    if request.user.is_superuser or request.user.role == "super_admin":
        return reports
    reports = reports.filter(school_id=request.user.school_id)
    if request.user.role in {"teacher", "class_teacher"}:
        reports = reports.filter(classroom__class_teacher=request.user)
    elif request.user.role == "parent":
        reports = reports.filter(
            status=ReportCard.Status.PUBLISHED,
            student__guardian_links__guardian__user=request.user,
            student__guardian_links__receives_academic_updates=True,
        ).distinct()
    return reports


def _can_prepare_report(request, report=None):
    if request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS:
        return True
    return request.user.role in {"teacher", "class_teacher"} and (
        report is None or report.classroom.class_teacher_id == request.user.id
    )


@login_required
def report_list(request):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view report cards.")
    reports = _reports_for(request)
    term_id = request.GET.get("term", "").strip()
    classroom_id = request.GET.get("classroom", "").strip()
    status = request.GET.get("status", "").strip()
    if term_id:
        reports = reports.filter(term_id=term_id)
    if classroom_id:
        reports = reports.filter(classroom_id=classroom_id)
    if status:
        reports = reports.filter(status=status)

    terms = Term.objects.select_related("academic_year")
    classrooms = ClassRoom.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        terms = terms.filter(academic_year__school_id=request.user.school_id)
        classrooms = classrooms.filter(school_id=request.user.school_id)
        if request.user.role in {"teacher", "class_teacher"}:
            classrooms = classrooms.filter(class_teacher=request.user)
    return render(request, "assessments/report_list.html", {
        "reports": reports,
        "terms": terms,
        "classrooms": classrooms,
        "term_id": term_id,
        "classroom_id": classroom_id,
        "status": status,
        "status_choices": ReportCard.Status.choices,
        "can_prepare": _can_prepare_report(request),
    })


@login_required
@transaction.atomic
def report_prepare(request):
    if not _can_prepare_report(request):
        return HttpResponseForbidden("You do not have permission to prepare report cards.")
    form = ReportBatchForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        term = form.cleaned_data["term"]
        classroom = form.cleaned_data["classroom"]
        try:
            created, updated, skipped = generate_report_cards(term=term, classroom=classroom, actor=request.user)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            log_action(
                request.user,
                "create" if created else "update",
                classroom,
                f"Prepared {created} new and refreshed {updated} draft report cards for {classroom.name}; skipped {skipped} published.",
            )
            messages.success(
                request,
                f"Reports prepared: {created} created, {updated} refreshed, {skipped} published cards left unchanged.",
            )
            return redirect(f"{reverse('assessments:report_list')}?term={term.pk}&classroom={classroom.pk}")
    return render(request, "assessments/report_prepare.html", {"form": form})


@login_required
def report_detail(request, pk):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view report cards.")
    report = get_object_or_404(_reports_for(request), pk=pk)
    results = report.subject_results.select_related("subject")
    return render(request, "assessments/report_detail.html", {
        "report": report,
        "position": class_position(report),
        "results": results,
        "can_edit": _can_prepare_report(request, report) and report.status == ReportCard.Status.DRAFT,
        "can_publish": (request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS)
        and report.status == ReportCard.Status.DRAFT,
        "can_reopen": (request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS)
        and report.status == ReportCard.Status.PUBLISHED,
    })


@login_required
def report_comments(request, pk):
    report = get_object_or_404(_reports_for(request), pk=pk)
    if not _can_prepare_report(request, report):
        return HttpResponseForbidden("You do not have permission to comment on this report.")
    if report.status != ReportCard.Status.DRAFT:
        messages.warning(request, "Published report cards must be reopened before comments can be changed.")
        return redirect("assessments:report_detail", pk=report.pk)
    form = ReportCommentForm(request.POST or None, instance=report, user=request.user)
    if request.method == "POST" and form.is_valid():
        report = form.save()
        log_action(request.user, "update", report, f"Updated report comments for {report.student.full_name}.")
        messages.success(request, "Report comments were saved.")
        return redirect("assessments:report_detail", pk=report.pk)
    return render(request, "assessments/report_comments.html", {"form": form, "report": report})


@login_required
@transaction.atomic
def report_publish(request, pk):
    if request.method != "POST" or not (request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS):
        return HttpResponseForbidden("Only academic leadership can publish report cards.")
    report = get_object_or_404(_reports_for(request).select_for_update(of=("self",)), pk=pk)
    if report.status != ReportCard.Status.DRAFT:
        messages.warning(request, "This report card is already published.")
    elif not report.subject_results.exists():
        messages.error(request, "This report has no subject results. Publish assessments and prepare it again first.")
    else:
        report.status = ReportCard.Status.PUBLISHED
        report.published_by = request.user
        report.published_at = timezone.now()
        report.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        log_action(request.user, "approve", report, f"Published report card for {report.student.full_name}.")
        notify_family("report", report, report.student_id)
        messages.success(request, "Report card published to the student and authorised guardians.")
    return redirect("assessments:report_detail", pk=report.pk)


@login_required
def report_reopen(request, pk):
    if request.method != "POST" or not (request.user.is_superuser or request.user.role in ASSESSMENT_MANAGERS):
        return HttpResponseForbidden("Only academic leadership can reopen report cards.")
    report = get_object_or_404(_reports_for(request), pk=pk)
    if report.status != ReportCard.Status.PUBLISHED:
        messages.warning(request, "Only published report cards can be reopened.")
    else:
        report.status = ReportCard.Status.DRAFT
        report.published_by = None
        report.published_at = None
        report.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        log_action(request.user, "update", report, f"Reopened report card for {report.student.full_name}.")
        messages.success(request, "Report card reopened for corrections.")
    return redirect("assessments:report_detail", pk=report.pk)
