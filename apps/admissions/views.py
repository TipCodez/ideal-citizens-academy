from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.audit.utils import log_action
from apps.notifications.services import notify_offer

from .forms import (
    AdmissionApplicationForm,
    AdmissionDecisionForm,
    AdmissionInterviewForm,
    ApplicantDocumentForm,
    OfferAcceptanceForm,
)
from .models import AdmissionApplication, AdmissionDecision, AdmissionOffer, ApplicantDocument
from .services import convert_application, matching_guardians


MANAGE_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "receptionist"}
DECIDE_ROLES = {"super_admin", "admin", "headteacher"}


def _applications_for(request):
    queryset = AdmissionApplication.objects.select_related(
        "school", "campus", "academic_year", "preferred_class", "converted_student"
    )
    if request.user.is_superuser or request.user.role == "super_admin":
        return queryset
    if request.user.school_id:
        return queryset.filter(school_id=request.user.school_id)
    return queryset.none()


def _can_manage(request):
    return request.user.is_superuser or request.user.role in MANAGE_ROLES


def _can_decide(request):
    return request.user.is_superuser or request.user.role in DECIDE_ROLES


@login_required
def application_list(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to view admission applications.")
    applications = _applications_for(request)
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    if query:
        applications = applications.filter(
            Q(application_number__icontains=query)
            | Q(first_name__icontains=query)
            | Q(middle_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(guardian_phone__icontains=query)
        )
    if status:
        applications = applications.filter(status=status)
    return render(
        request,
        "admissions/application_list.html",
        {
            "applications": applications,
            "query": query,
            "status": status,
            "status_choices": AdmissionApplication.Status.choices,
            "can_manage": _can_manage(request),
        },
    )


@login_required
def application_detail(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to view admission applications.")
    application = get_object_or_404(
        _applications_for(request).prefetch_related("documents", "interviews__interviewer"), pk=pk
    )
    return render(
        request,
        "admissions/application_detail.html",
        {
            "application": application,
            "matching_guardians": matching_guardians(application),
            "can_manage": _can_manage(request),
            "can_decide": _can_decide(request),
        },
    )


def _application_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage admission applications.")
    application = get_object_or_404(_applications_for(request), pk=pk) if pk else None
    if application and application.status not in {AdmissionApplication.Status.DRAFT, AdmissionApplication.Status.SUBMITTED}:
        messages.warning(request, "Applications can only be edited while draft or submitted.")
        return redirect("admissions:application_detail", pk=application.pk)
    form = AdmissionApplicationForm(request.POST or None, instance=application, user=request.user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not application:
            obj.created_by = request.user
        obj.save()
        action = "update" if application else "create"
        log_action(request.user, action, obj, f"{action.title()}d admission application {obj.application_number}.")
        messages.success(request, f"Application {obj.application_number} was saved as a draft.")
        return redirect("admissions:application_detail", pk=obj.pk)
    return render(
        request,
        "admissions/application_form.html",
        {"form": form, "application": application, "mode": "edit" if application else "create"},
    )


@login_required
def application_create(request):
    return _application_form(request)


@login_required
def application_edit(request, pk):
    return _application_form(request, pk)


@login_required
def application_submit(request, pk):
    if request.method != "POST" or not _can_manage(request):
        return HttpResponseForbidden("This action is not permitted.")
    application = get_object_or_404(_applications_for(request), pk=pk)
    if application.status != AdmissionApplication.Status.DRAFT:
        messages.warning(request, "Only draft applications can be submitted.")
    else:
        application.status = AdmissionApplication.Status.SUBMITTED
        application.submitted_at = timezone.now()
        application.save(update_fields=["status", "submitted_at", "updated_at"])
        log_action(request.user, "update", application, f"Submitted admission application {application.application_number} for review.")
        messages.success(request, f"Application {application.application_number} was submitted for review.")
    return redirect("admissions:application_detail", pk=application.pk)


@login_required
def document_create(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage applicant documents.")
    application = get_object_or_404(_applications_for(request), pk=pk)
    form = ApplicantDocumentForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        document = form.save(commit=False)
        document.application = application
        document.created_by = request.user
        if document.status in {ApplicantDocument.Status.VERIFIED, ApplicantDocument.Status.REJECTED}:
            document.verified_by = request.user
            document.verified_at = timezone.now()
        document.save()
        log_action(request.user, "create", document, f"Added {document.get_document_type_display()} to {application.application_number}.")
        messages.success(request, "Applicant document was saved.")
        return redirect("admissions:application_detail", pk=application.pk)
    return render(request, "admissions/document_form.html", {"form": form, "application": application})


@login_required
def interview_create(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage admission interviews.")
    application = get_object_or_404(_applications_for(request), pk=pk)
    form = AdmissionInterviewForm(request.POST or None, school=application.school)
    if request.method == "POST" and form.is_valid():
        interview = form.save(commit=False)
        interview.application = application
        interview.created_by = request.user
        interview.save()
        if application.status == AdmissionApplication.Status.SUBMITTED:
            application.status = AdmissionApplication.Status.UNDER_REVIEW
            application.save(update_fields=["status", "updated_at"])
        log_action(request.user, "create", interview, f"Recorded admission interview for {application.application_number}.")
        messages.success(request, "Interview record was saved.")
        return redirect("admissions:application_detail", pk=application.pk)
    return render(request, "admissions/interview_form.html", {"form": form, "application": application})


@login_required
@transaction.atomic
def application_decide(request, pk):
    if not _can_decide(request):
        return HttpResponseForbidden("Only authorised school leadership can make admission decisions.")
    application = get_object_or_404(_applications_for(request).select_for_update(of=("self",)), pk=pk)
    if hasattr(application, "decision"):
        messages.warning(request, "A decision has already been recorded and cannot be silently overwritten.")
        return redirect("admissions:application_detail", pk=application.pk)
    if application.status not in {AdmissionApplication.Status.SUBMITTED, AdmissionApplication.Status.UNDER_REVIEW}:
        messages.warning(request, "Submit the application before recording a decision.")
        return redirect("admissions:application_detail", pk=application.pk)
    form = AdmissionDecisionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        decision = AdmissionDecision.objects.create(
            application=application,
            decision=form.cleaned_data["decision"],
            reason=form.cleaned_data["reason"],
            decided_by=request.user,
            created_by=request.user,
        )
        application.status = decision.decision
        application.save(update_fields=["status", "updated_at"])
        if decision.decision == AdmissionDecision.Decision.APPROVED:
            offer = AdmissionOffer.objects.create(
                application=application,
                reference=f"{application.application_number}-OFFER",
                expires_on=form.cleaned_data["expires_on"],
                conditions=form.cleaned_data["conditions"],
                created_by=request.user,
            )
            notify_offer(offer)
        action = "approve" if decision.decision == AdmissionDecision.Decision.APPROVED else "update"
        log_action(request.user, action, application, f"Recorded {decision.get_decision_display().lower()} decision for {application.application_number}.")
        messages.success(request, f"The application was {decision.get_decision_display().lower()}.")
        return redirect("admissions:application_detail", pk=application.pk)
    return render(request, "admissions/decision_form.html", {"form": form, "application": application})


@login_required
def offer_accept(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to confirm an offer.")
    application = get_object_or_404(_applications_for(request), pk=pk, status=AdmissionApplication.Status.APPROVED)
    offer = get_object_or_404(AdmissionOffer, application=application)
    if offer.accepted_at:
        messages.info(request, "This offer has already been accepted.")
        return redirect("admissions:application_detail", pk=application.pk)
    if offer.expires_on < timezone.localdate():
        messages.error(request, "This admission offer has expired and cannot be accepted.")
        return redirect("admissions:application_detail", pk=application.pk)
    form = OfferAcceptanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        offer.accepted_by_name = form.cleaned_data["accepted_by_name"]
        offer.accepted_at = timezone.now()
        offer.save(update_fields=["accepted_by_name", "accepted_at", "updated_at"])
        log_action(request.user, "update", offer, f"Confirmed acceptance of offer {offer.reference}.")
        messages.success(request, "Offer acceptance was confirmed. The application can now be converted.")
        return redirect("admissions:application_detail", pk=application.pk)
    return render(request, "admissions/offer_accept_form.html", {"form": form, "application": application, "offer": offer})


@login_required
def application_convert(request, pk):
    if request.method != "POST" or not _can_manage(request):
        return HttpResponseForbidden("This action is not permitted.")
    application = get_object_or_404(_applications_for(request), pk=pk)
    try:
        guardian_id = request.POST.get("verified_guardian", "")
        if guardian_id and (not guardian_id.isdecimal() or len(guardian_id) > 18):
            raise ValidationError("Select a valid guardian.")
        student, created = convert_application(application, request.user, guardian_id)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
        return redirect("admissions:application_detail", pk=application.pk)
    if created:
        log_action(request.user, "create", student, f"Converted {application.application_number} into student {student.admission_number}.")
        messages.success(request, f"Application converted successfully. Student number: {student.admission_number}.")
    else:
        messages.info(request, "This application had already been converted.")
    return redirect("students:student_detail", pk=student.pk)
