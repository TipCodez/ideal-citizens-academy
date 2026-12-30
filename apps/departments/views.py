from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods

from apps.audit.utils import log_action
from apps.organisations.models import School
from .forms import register_form
from .models import Appointment, Book, Leave, Loan, Movement, StaffRecord, Trip
from .registers import REGISTERS, allowed, filters, records, transitions


def department_view(view):
    @never_cache
    @login_required
    @wraps(view)
    def wrapped(request, key, **kwargs):
        spec = REGISTERS.get(key)
        if spec is None:
            raise Http404
        if not allowed(request.user, spec):
            return HttpResponseForbidden("You do not have access to this department.")
        with transaction.atomic():
            if request.method == "POST":
                # Serialize cross-record checks (leave dates, trip rosters and balances)
                # within this school, including races where no matching row exists yet.
                School.objects.select_for_update().get(pk=request.user.school_id)
            return view(request, key, spec, **kwargs)
    return wrapped


def _related(qs):
    model = qs.model
    if model is Book:
        return qs.annotate(on_loan=Exists(Loan.objects.filter(book=OuterRef("pk"), returned_at__isnull=True)))
    if model is Trip:
        return qs.select_related("route", "vehicle", "driver").prefetch_related("passengers")
    if model is Appointment:
        return qs.select_related("student", "follow_up").order_by("-scheduled_at", "-pk")
    if model is Leave:
        return qs.select_related("employee", "reviewed_by")
    if model is StaffRecord:
        return qs.select_related("employee")
    if model is Loan:
        return qs.select_related("book", "borrower", "received_by")
    if model is Movement:
        return qs.select_related("item", "created_by")
    return qs


@department_view
@require_http_methods(["GET", "HEAD"])
def register(request, key, spec):
    qs = records(request.user, spec)
    options = filters(spec.model)
    selected = request.GET.get("status", "")
    if selected in options:
        qs = qs.filter(options[selected][1])
    query = request.GET.get("q", "").strip()[:100] if spec.search else ""
    if query:
        match = Q()
        for field in spec.search:
            match |= Q(**{f"{field}__icontains": query})
        qs = qs.filter(match)
    qs = _related(qs)
    if spec.model is Appointment and selected == "scheduled":
        qs = qs.order_by("scheduled_at", "pk")
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    for entry in page:
        entry.actions = transitions(entry, request.user)
    return render(request, "departments/register.html", {
        "key": key, "spec": spec, "page": page, "query": query, "today": timezone.localdate(),
        "options": options, "selected": selected, "private": spec.model is Appointment,
    })


def _save(form):
    entry = form.save(commit=False)
    if isinstance(entry, Movement):
        item = entry.item
        delta = entry.quantity if entry.direction == "receive" else -entry.quantity
        item.balance += delta
        item.save(update_fields=["balance", "updated_at"])
        entry.balance_after = item.balance
    entry.save()
    form.save_m2m()
    return entry


@department_view
@require_http_methods(["GET", "POST"])
def edit(request, key, spec, pk=None, follow_up=False):
    entry = previous = None
    if follow_up:
        if spec.model is not Appointment:
            raise Http404
        previous = get_object_or_404(
            records(request.user, spec), pk=pk, status__in=["seen", "referred", "missed"],
            follow_up__isnull=True, student__school_id=request.user.school_id, student__status="active",
        )
    elif pk:
        if not spec.editable:
            raise Http404
        entry = get_object_or_404(records(request.user, spec), pk=pk)
    form = register_form(spec, request.user, request.POST if request.method == "POST" else None, entry, previous)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                saved = _save(form)
        except IntegrityError:
            form.add_error(None, "This record already exists or conflicts with another entry. Check the details.")
        else:
            log_action(request.user, "update" if entry else "create", saved, f"Saved record in {spec.label}.")
            messages.success(request, "Record saved.")
            return redirect("departments:register", key=key)
    return render(request, "departments/form.html", {
        "key": key, "spec": spec, "form": form, "previous": previous,
        "heading": "Schedule follow-up" if previous else "Edit record" if entry else spec.create_label,
    })


@department_view
@require_POST
def transition(request, key, spec, pk):
    entry = get_object_or_404(records(request.user, spec), pk=pk)
    action = request.POST.get("action")
    if action not in transitions(entry, request.user):
        return HttpResponseBadRequest("This action is unavailable. Refresh the register.")
    if isinstance(entry, Loan):
        entry.returned_at = timezone.now()
        entry.received_by = request.user
    else:
        if isinstance(entry, Leave):
            entry.reviewed_by = request.user
            entry.reviewed_at = timezone.now()
        if isinstance(entry, Trip) and action == "started":
            busy = Trip.objects.filter(school=entry.school_id, status="started").filter(
                Q(driver=entry.driver) | Q(vehicle=entry.vehicle) | Q(passengers__in=entry.passengers.all())
            )
            if busy.exists():
                messages.error(request, "Finish the conflicting trip first.")
                return redirect("departments:register", key=key)
        entry.status = action
    entry.save()
    description = "Updated private appointment." if isinstance(entry, Appointment) else f"{spec.label} · {action}."
    log_action(request.user, "approve" if action == "approved" else "update", entry, description)
    messages.success(request, "Register updated.")
    return redirect("departments:register", key=key)
