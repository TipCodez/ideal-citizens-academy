from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.utils import log_action
from apps.departments.registers import summary

from .models import DepartmentTask


DEPARTMENTS = {
    "hr_officer": ("People operations", ["Staff onboarding", "Leave review", "Contract renewal", "Training"]),
    "librarian": ("Library workspace", ["Catalogue books", "Loan return", "Reservation pickup", "Shelf check"]),
    "nurse": ("School health workspace", ["Clinic appointment", "Follow-up", "Supply check", "First aid kit review"]),
    "transport_officer": ("Transport workspace", ["Morning pickup", "Afternoon drop-off", "Vehicle check", "Route review"]),
    "storekeeper": ("Stores workspace", ["Receive delivery", "Issue supplies", "Stock count", "Reorder supplies"]),
    "counsellor": ("Counselling workspace", ["Appointment", "Follow-up", "Referral review", "Group session"]),
}


class TaskForm(forms.ModelForm):
    class Meta:
        model = DepartmentTask
        fields = ["activity", "due_on", "reference"]
        labels = {"due_on": "Due date", "reference": "Reference code (optional)"}
        widgets = {
            "due_on": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "ica-input"}),
            "reference": forms.TextInput(attrs={"class": "ica-input", "autocomplete": "off"}),
        }
        help_texts = {"reference": "Use a code only. Leave names and personal details out."}

    def __init__(self, role, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["activity"] = forms.ChoiceField(
            choices=[(name, name) for name in DEPARTMENTS[role][1]],
            widget=forms.Select(attrs={"class": "ica-input"}),
        )
        self.fields["due_on"].initial = timezone.localdate
        if role in {"nurse", "counsellor"}:
            self.fields.pop("reference")


def _tasks(user):
    return DepartmentTask.objects.filter(owner=user, role=user.role, school_id=user.school_id)


def department_context(request, today, form=None):
    user = request.user
    context = {
        "department": True,
        "workspace_title": DEPARTMENTS[user.role][0],
        "workspace_subtitle": "Manage department records and plan your personal tasks.",
    }
    if not user.school_id:
        return context
    tasks = _tasks(user)
    pending = Q(completed_at__isnull=True)
    filters = {
        "open": ("Open tasks", pending),
        "overdue": ("Overdue", pending & Q(due_on__lt=today)),
        "today": ("Due today", pending & Q(due_on=today)),
        "done": ("Completed", ~pending),
    }
    selection = request.GET.get("list")
    counts = tasks.aggregate(**{key: Count("pk", filter=condition) for key, (_, condition) in filters.items()})
    if selection not in filters or form is not None:
        selection = "open"
    items = tasks.filter(filters[selection][1])
    if selection == "done":
        items = items.order_by("-completed_at", "-pk")
    context.update(
        register_summary=list(summary(user)),
        metrics=[
            {"label": label, "value": counts[key], "key": key}
            for key, (label, _) in filters.items()
        ],
        task_form=form or TaskForm(user.role),
        task_page=Paginator(items, 10).get_page(request.GET.get("page")),
        selection=selection, task_heading=filters[selection][0], completed=selection == "done", today=today,
    )
    return context


@login_required
@require_POST
@transaction.atomic
def update_task(request, pk):
    user = request.user
    if user.role not in DEPARTMENTS or not user.school_id or user.is_superuser:
        return HttpResponseForbidden()
    task = get_object_or_404(_tasks(user).select_for_update(), pk=pk)
    complete = request.POST.get("action") == "complete"
    if request.POST.get("action") not in {"complete", "reopen"}:
        return HttpResponseForbidden()
    if bool(task.completed_at) != complete:
        task.completed_at = timezone.now() if complete else None
        task.save(update_fields=["completed_at"])
        message = "Task completed." if complete else "Task reopened."
        log_action(user, "update", task, message)
        messages.success(request, message)
    return redirect("dashboard:home")
