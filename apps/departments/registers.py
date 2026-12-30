from dataclasses import dataclass
from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.permissions import ADMIN_ROLES
from .models import Appointment, Book, Item, Leave, Loan, Movement, Route, StaffRecord, Trip, Vehicle


@dataclass(frozen=True)
class Register:
    role: str
    label: str
    create_label: str
    model: type
    fields: tuple
    search: tuple
    editable: bool = False


REGISTERS = {
    "staff": Register("hr_officer", "Staff records", "Add staff record", StaffRecord,
                      ("employee", "staff_number", "job_title", "department", "joined_on", "contract_end", "status"),
                      ("staff_number", "employee__first_name", "employee__last_name", "job_title", "department"), True),
    "leave": Register("hr_officer", "Staff leave", "Request leave", Leave,
                      ("employee", "category", "start_date", "end_date"),
                      ("employee__username", "employee__first_name", "employee__last_name")),
    "books": Register("librarian", "Book catalogue", "Add copy", Book,
                      ("accession", "title", "author", "shelf"), ("accession", "title", "author"), True),
    "loans": Register("librarian", "Book loans", "Issue book", Loan,
                      ("book", "borrower", "due_on"), ("book__title", "book__accession", "borrower__admission_number")),
    "items": Register("storekeeper", "Stock levels", "Add item", Item,
                      ("code", "name", "unit", "reorder_level"), ("code", "name"), True),
    "movements": Register("storekeeper", "Stock movements", "Receive or issue", Movement,
                          ("item", "direction", "quantity", "reference"), ("item__name", "item__code", "reference")),
    "routes": Register("transport_officer", "Routes", "Add route", Route, ("name", "stops"), ("name", "stops"), True),
    "vehicles": Register("transport_officer", "Vehicles", "Add vehicle", Vehicle,
                         ("registration", "seats"), ("registration",), True),
    "trips": Register("transport_officer", "Trips", "Plan trip", Trip,
                      ("route", "vehicle", "driver", "departure", "arrival", "passengers"),
                      ("route__name", "vehicle__registration", "driver__username")),
    "clinic": Register("nurse", "Clinic visits", "Book visit", Appointment, ("student", "scheduled_at"), ()),
    "counselling": Register("counsellor", "Counselling appointments", "Book appointment", Appointment,
                            ("student", "scheduled_at"), ()),
}


def allowed(user, register):
    if not user.is_authenticated or not user.school_id or user.is_suspended or not user.is_active:
        return False
    if register.model is Appointment:
        return user.role == register.role
    return user.role == register.role or user.role in ADMIN_ROLES or user.is_superuser


def navigation(request):
    links = [(key, reg) for key, reg in REGISTERS.items() if allowed(request.user, reg)]
    return {"department_links": links}


def records(user, register):
    if not allowed(user, register):
        return register.model.objects.none()
    qs = register.model.objects.filter(school_id=user.school_id)
    if register.model is Appointment:
        return qs.filter(created_by=user, service=register.role)
    return qs


def filters(model):
    if model is StaffRecord:
        today = timezone.localdate()
        return {
            "onboarding": ("Onboarding", Q(status="onboarding")),
            "active": ("Active", Q(status="active")),
            "renew": ("Due in 30 days", ~Q(status="ended") & Q(contract_end__range=(today, today + timedelta(days=30)))),
            "expired": ("Past contract end", ~Q(status="ended") & Q(contract_end__lt=today)),
            "ended": ("Ended", Q(status="ended")),
        }
    if model is Book:
        return {"available": ("Available", ~Q(pk__in=Loan.objects.filter(returned_at__isnull=True).values("book_id")))}
    if model is Loan:
        open_loan = Q(returned_at__isnull=True)
        return {
            "open": ("On loan", open_loan),
            "late": ("Overdue", open_loan & Q(due_on__lt=timezone.localdate())),
            "returned": ("Returned", ~open_loan),
        }
    if model is Item:
        return {"low": ("Reorder", Q(balance__lte=F("reorder_level")))}
    if model in (Trip, Leave, Appointment, Movement):
        field = "direction" if model is Movement else "status"
        return {value: (label, Q(**{field: value})) for value, label in model._meta.get_field(field).choices}
    return {}


def summary(user):
    highlights = {
        "staff": ("renew", "contracts ending within 30 days"),
        "leave": ("pending", "awaiting review"), "books": ("available", "available copies"),
        "loans": ("late", "overdue loans"), "items": ("low", "items to reorder"),
        "movements": (None, "stock movements"), "trips": ("planned", "planned trips"),
        "vehicles": (None, "registered vehicles"), "routes": (None, "routes"),
        "clinic": ("scheduled", "scheduled visits"), "counselling": ("scheduled", "scheduled appointments"),
    }
    for key, spec in REGISTERS.items():
        if spec.role == user.role and allowed(user, spec):
            status, label = highlights[key]
            qs = records(user, spec)
            if status:
                qs = qs.filter(filters(spec.model)[status][1])
            yield key, spec.label, qs.count(), label, status


def transitions(entry, user):
    if isinstance(entry, Leave):
        if entry.status == "pending":
            if user.pk in (entry.employee_id, entry.created_by_id):
                return {"cancelled": "Withdraw"}
            return {"approved": "Approve", "declined": "Decline"}
    elif isinstance(entry, Loan) and not entry.returned_at:
        return {"returned": "Record return"}
    elif isinstance(entry, Trip):
        if entry.status == "planned":
            return {"started": "Start trip", "cancelled": "Cancel"}
        if entry.status == "started":
            return {"completed": "Finish trip"}
    elif isinstance(entry, Appointment) and entry.status == "scheduled":
        actions = {"cancelled": "Cancel"}
        if entry.scheduled_at <= timezone.now():
            actions.update(seen="Seen", referred="Referred", missed="Missed")
        return actions
    return {}
