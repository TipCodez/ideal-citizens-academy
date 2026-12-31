"""Student requests are routed to staff, never applied as direct record edits."""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.permissions import SCHOOL_LEADERSHIP_ROLES, has_role
from apps.audit.utils import log_action
from apps.notifications.services import notify_request

from .models import RequestUpdate, StudentRequest
from .student import linked_students


class TicketForm(forms.ModelForm):
    class Meta:
        model = StudentRequest
        fields = ("category", "subject", "description")
        labels = {"category": "What do you need help with?", "description": "Details"}
        widgets = {
            "category": forms.Select(attrs={"class": "ica-input"}),
            "subject": forms.TextInput(attrs={"class": "ica-input"}),
            "description": forms.Textarea(attrs={"class": "ica-input", "rows": 5}),
        }
        help_texts = {
            "description": "For corrections, include the date, subject or reference and what needs changing. "
                           "Never share passwords, verification codes or payment PINs.",
        }


class UpdateForm(forms.Form):
    status = forms.ChoiceField(choices=StudentRequest.Status.choices[1:], widget=forms.Select(attrs={"class": "ica-input"}))
    message = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={"class": "ica-input", "rows": 4}))
    revision = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, ticket, staff, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["revision"] = ticket.updated_at.isoformat()
        if not staff:
            del self.fields["status"]
        else:
            self.fields["message"].help_text = "Visible to the student. Explain the decision or next step."


def scope(user):
    tickets = StudentRequest.objects.filter(school_id=F("student__school_id"), school__is_active=True)
    if has_role(user, "super_admin"):
        return tickets
    tickets = tickets.filter(school_id=user.school_id)
    if has_role(user, *SCHOOL_LEADERSHIP_ROLES):
        return tickets
    if user.role == "academic_officer":
        return tickets.filter(category__in=["attendance", "result", "document"])
    if user.role == "accountant":
        return tickets.filter(category="payment")
    if user.role == "student":
        return tickets.filter(student__in=linked_students(user), created_by=user)
    return tickets.none()


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def requests(request):
    user = request.user
    learner = None
    form = None
    if user.role == "student" and not user.is_superuser:
        learner = get_object_or_404(linked_students(user).select_for_update(of=("self",))
                                    if request.method == "POST" else linked_students(user))
        initial = request.GET.get("category")
        form = TicketForm(request.POST if request.method == "POST" else None, initial={"category": initial})
        if form.is_valid():
            ticket = form.save(commit=False)
            ticket.student = learner
            ticket.school_id = learner.school_id
            ticket.created_by = user
            recent = scope(user).filter(created_at__gte=timezone.now() - timedelta(minutes=10))
            duplicate = recent.filter(category=ticket.category, subject=ticket.subject,
                                      description=ticket.description).first()
            if duplicate:
                return redirect("dashboard:request_detail", pk=duplicate.pk)
            if recent.count() >= 5:
                form.add_error(None, "You have sent several requests. Try again in ten minutes.")
            else:
                ticket.save()
                log_action(user, "create", ticket, "Submitted student request.")
                messages.success(request, f"{ticket} sent to {ticket.department}.")
                return redirect("dashboard:request_detail", pk=ticket.pk)
    elif not has_role(user, *SCHOOL_LEADERSHIP_ROLES, "academic_officer", "accountant") or request.method == "POST":
        return HttpResponseForbidden()
    tickets = scope(user).select_related("school", "student", "assigned_to")
    selected = request.GET.get("filter")
    if selected in StudentRequest.Status.values:
        tickets = tickets.filter(status=selected)
    return render(request, "dashboard/requests.html", {
        "learner": learner, "form": form, "states": StudentRequest.Status.choices,
        "page": Paginator(tickets, 20).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def detail(request, pk):
    user = request.user
    staff = user.role != "student" or user.is_superuser
    post = request.method == "POST"
    tickets = scope(user).select_related("student", "school", "assigned_to")
    ticket = get_object_or_404(tickets.select_for_update(of=("self",)) if post else tickets, pk=pk)
    form = UpdateForm(request.POST if post else None, staff=staff, ticket=ticket)
    if post and ticket.closed:
        return HttpResponseForbidden("This request is closed.")
    if form.is_valid():
        if form.cleaned_data["revision"] != ticket.updated_at.isoformat():
            messages.warning(request, "This request was updated. Read the latest response before replying.")
            return redirect("dashboard:request_detail", pk=pk)
        if staff:
            if ticket.assigned_to_id not in (None, user.pk) and not has_role(user, *SCHOOL_LEADERSHIP_ROLES):
                return HttpResponseForbidden("Another officer is handling this request.")
            ticket.assigned_to = user
            ticket.status = form.cleaned_data["status"]
        ticket.save(update_fields=["assigned_to", "status", "updated_at"])
        update = RequestUpdate.objects.create(ticket=ticket, created_by=user, message=form.cleaned_data["message"],
                                               status=ticket.status, staff_reply=staff)
        if staff:
            notify_request(update)
        log_action(user, "update", ticket, f"Request update: {ticket.get_status_display()}.")
        return redirect("dashboard:request_detail", pk=pk)
    return render(request, "dashboard/request_detail.html", {
        "ticket": ticket, "staff": staff, "form": form, "updates": ticket.updates.select_related("created_by"),
    })
