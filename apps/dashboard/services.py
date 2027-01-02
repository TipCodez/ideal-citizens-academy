"""Private planning and school-reviewed student clearance."""
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.permissions import SCHOOL_LEADERSHIP_ROLES, has_role
from apps.audit.utils import log_action
from apps.departments.models import Loan
from apps.students.models import Student

from .learning import plans
from .models import Clearance, StudyPlan
from .portal import student_invoices
from .student import account_only, current_class, portal_learner


class PlanForm(forms.ModelForm):
    class Meta:
        model = StudyPlan
        fields = ["title", "starts", "minutes", "notes"]
        labels = {"title": "Study goal", "starts": "Date and time", "minutes": "Remind me"}
        widgets = {
            "title": forms.TextInput(attrs={"class": "ica-input"}),
            "starts": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "ica-input"}),
            "minutes": forms.Select(attrs={"class": "ica-input"}),
            "notes": forms.Textarea(attrs={"class": "ica-input", "rows": 3}),
        }

    def clean_starts(self):
        starts = self.cleaned_data["starts"]
        if starts <= timezone.now():
            raise forms.ValidationError("Choose a future date and time.")
        return starts


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def planner(request, pk=None):
    post = request.method == "POST"
    learner = portal_learner(request.user, lock=post)
    if not learner:
        return account_only(request)
    sessions = plans(learner)
    plan = get_object_or_404(sessions, pk=pk) if pk else StudyPlan(student=learner, created_by=request.user)
    action = request.POST.get("action", "save")
    if post and pk and request.POST.get("revision") != plan.updated_at.isoformat():
        messages.warning(request, "The session changed. Review it and try again.")
        return redirect("dashboard:planner")
    if post and pk and action in ("done", "reopen", "remove"):
        if action == "remove":
            plan.delete()
            messages.success(request, "Session removed.")
        else:
            plan.completed_at = timezone.now() if action == "done" else None
            plan.save(update_fields=["completed_at", "updated_at"])
        return redirect("dashboard:planner")
    if plan.completed_at or action != "save":
        raise Http404
    form = PlanForm(request.POST if post else None, instance=plan)
    if post and form.is_valid():
        plan.remind_at = plan.starts - timedelta(minutes=plan.minutes)
        form.save()
        messages.success(request, "Study session saved to your calendar.")
        return redirect("dashboard:planner")
    return render(request, "dashboard/planner.html", {
        "section": "planner", "learner": learner, "form": form, "plan": plan, "now": timezone.now(),
        "pending": sessions.filter(completed_at=None), "done": sessions.exclude(completed_at=None).order_by("-completed_at"),
    })


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Clearance
        fields = ["status", "note"]
        labels = {"note": "Message to the student"}
        widgets = {"status": forms.Select(attrs={"class": "ica-input"}),
                   "note": forms.Textarea(attrs={"class": "ica-input", "rows": 3})}

    def clean(self):
        data = super().clean()
        if data.get("status") == "hold" and not data.get("note"):
            self.add_error("note", "Explain what the student needs to do.")
        return data


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def clearance(request, pk=None):
    post = request.method == "POST"
    if pk is not None:
        if not has_role(request.user, *SCHOOL_LEADERSHIP_ROLES) or request.user.is_suspended:
            raise Http404
        students = Student.objects.filter(school__is_active=True, status="active")
        if not has_role(request.user, "super_admin"):
            students = students.filter(school_id=request.user.school_id)
            if request.user.campus_id:
                students = students.filter(campus_id=request.user.campus_id)
        learner = get_object_or_404(students.select_for_update() if post else students, pk=pk)
    else:
        if post:
            raise Http404
        learner = portal_learner(request.user)
        if not learner:
            return account_only(request)
    enrollment = current_class(learner)
    loans = list(Loan.objects.filter(
        borrower=learner, school_id=learner.school_id, book__school_id=learner.school_id, returned_at=None,
    ).select_related("book").order_by("due_on"))
    balance = sum((i.balance_due for i in student_invoices(learner)), Decimal("0.00"))
    blocked = balance > 0 or bool(loans)
    review = Clearance.objects.filter(enrollment=enrollment).first() if enrollment else None
    revision = review.updated_at.isoformat() if review else "new"
    status = review.get_status_display() if review else "Pending review"
    if blocked:
        status = "Action needed"
    show_note = review and (not blocked or review.status != "cleared")
    form = None
    if pk and enrollment:
        if post and (request.POST.get("revision") != revision or request.POST.get("enrollment") != str(enrollment.pk)):
            messages.warning(request, "The enrollment or decision changed. Review it before continuing.")
            return redirect("dashboard:review_clearance", pk=pk)
        form = ReviewForm(request.POST if post else None, initial={
            "status": review.status if review else "pending", "note": review.note if review else "",
        })
        if post and form.is_valid():
            if blocked and form.cleaned_data["status"] == "cleared":
                form.add_error("status", "Resolve the outstanding balance and library loans first.")
            else:
                decision, created = Clearance.objects.update_or_create(
                    enrollment=enrollment, defaults={**form.cleaned_data, "created_by": request.user},
                )
                log_action(request.user, "create" if created else "update", decision,
                           f"Clearance for enrollment {enrollment.pk}: {decision.status}.")
                messages.success(request, "Clearance updated.")
                return redirect("dashboard:review_clearance", pk=pk)
    return render(request, "dashboard/clearance.html", {
        "learner": learner, "enrollment": enrollment, "balance": balance, "loans": loans,
        "review": review, "show_note": show_note, "revision": revision, "status": status,
        "form": form, "staff_view": pk is not None,
    })
