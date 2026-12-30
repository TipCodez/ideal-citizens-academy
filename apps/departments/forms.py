from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.students.models import Student
from .models import Appointment, Book, Item, Leave, Loan, Movement, Route, StaffRecord, Trip, Vehicle


def staff(user):
    return User.objects.filter(
        school_id=user.school_id, is_active=True, is_suspended=False,
    ).exclude(role__in=["student", "parent", "super_admin"]).exclude(is_superuser=True)


def available_books(school_id):
    return Book.objects.filter(school_id=school_id).exclude(
        pk__in=Loan.objects.filter(returned_at__isnull=True).values("book_id")
    )


def register_form(register, user, data=None, instance=None, previous=None):
    model = register.model
    if instance is None:
        instance = model(school_id=user.school_id, created_by=user)
    fields = register.fields
    if model is Appointment:
        instance.service = register.role
        if previous:
            fields = ("scheduled_at",)
            instance.student = previous.student
            instance.follow_up_of = previous
    form_type = forms.modelform_factory(model, form=EntryForm, fields=fields)
    return form_type(data=data, instance=instance, user=user)


class EntryForm(forms.ModelForm):
    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        learners = Student.objects.filter(school_id=user.school_id, status=Student.Status.ACTIVE)
        choices = {
            "employee": staff(user),
            "driver": staff(user).filter(role="transport_officer"),
            "book": available_books(user.school_id),
            "borrower": learners,
            "student": learners,
            "passengers": learners,
            "route": Route.objects.filter(school_id=user.school_id),
            "vehicle": Vehicle.objects.filter(school_id=user.school_id),
            "item": Item.objects.filter(school_id=user.school_id),
        }
        for name, field in self.fields.items():
            if name in choices:
                field.queryset = choices[name]
            if name in {"driver", "employee"}:
                field.label_from_instance = lambda account: f"{account} (@{account.username})"
            if isinstance(field, forms.DateTimeField):
                field.widget = forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"})
            elif isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
            field.widget.attrs["class"] = "ica-input"
        if "passengers" in self.fields:
            self.fields["passengers"].help_text = "Select one or more learners. On desktop use Ctrl or Command to select several."
        if self.instance.pk and isinstance(self.instance, Item) and self.instance.movements.exists():
            self.fields["unit"].disabled = True
        if isinstance(self.instance, StaffRecord):
            employee = self.fields["employee"]
            if self.instance.pk:
                employee.queryset = User.objects.filter(pk=self.instance.employee_id, school_id=user.school_id)
                employee.disabled = True
            else:
                employee.queryset = employee.queryset.exclude(
                    pk__in=StaffRecord.objects.filter(school_id=user.school_id).values("employee_id")
                )

    def clean(self):
        values = super().clean()
        if self.errors:
            return values
        for field in ("accession", "registration", "code", "reference", "staff_number"):
            if field in values:
                values[field] = values[field].upper()
        obj = self.instance
        if isinstance(obj, StaffRecord):
            if values["contract_end"] and values["contract_end"] < values["joined_on"]:
                self.add_error("contract_end", "The contract cannot end before the joining date.")
        elif isinstance(obj, Leave):
            if values["end_date"] < values["start_date"]:
                self.add_error("end_date", "Choose a date on or after the start date.")
            elif Leave.objects.filter(
                school_id=obj.school_id, employee=values["employee"], status__in=["pending", "approved"],
                start_date__lte=values["end_date"], end_date__gte=values["start_date"],
            ).exists():
                self.add_error("start_date", "This overlaps a pending or approved leave request.")
        elif isinstance(obj, Loan):
            if values["due_on"] < timezone.localdate():
                self.add_error("due_on", "The due date cannot be in the past.")
        elif isinstance(obj, Movement):
            if values["direction"] == "issue" and values["quantity"] > values["item"].balance:
                self.add_error("quantity", "There is not enough stock for this issue.")
            if values["direction"] == "receive" and values["quantity"] + values["item"].balance > 2147483647:
                self.add_error("quantity", "This receipt exceeds the maximum stock balance.")
        elif isinstance(obj, Appointment):
            when = values["scheduled_at"]
            if obj.follow_up_of_id and when <= obj.follow_up_of.scheduled_at:
                self.add_error("scheduled_at", "Choose a time after the original appointment.")
            student = obj.student if obj.student_id else values["student"]
            if Appointment.objects.filter(
                school_id=obj.school_id, service=obj.service, scheduled_at=when, status="scheduled",
            ).filter(Q(created_by=self.user) | Q(student=student)).exists():
                self.add_error("scheduled_at", "This time is already booked.")
        elif isinstance(obj, Trip):
            if values["arrival"] <= values["departure"]:
                self.add_error("arrival", "Expected arrival must be after departure.")
            if len(values["passengers"]) > values["vehicle"].seats:
                self.add_error("passengers", "The passenger list exceeds the vehicle capacity.")
            if self.errors:
                return values
            if Trip.objects.filter(
                school_id=obj.school_id, status__in=["planned", "started"],
                departure__lt=values["arrival"], arrival__gt=values["departure"],
            ).filter(
                Q(driver=values["driver"]) | Q(vehicle=values["vehicle"]) | Q(passengers__in=values["passengers"])
            ).exists():
                raise forms.ValidationError("The driver, vehicle or a passenger is already booked for this time.")
        elif isinstance(obj, Vehicle) and obj.pk:
            if obj.trip_set.filter(status__in=["planned", "started"]).exists():
                raise forms.ValidationError("Finish or cancel active trips before changing the vehicle.")
        elif isinstance(obj, Route) and obj.pk:
            if obj.trip_set.filter(status__in=["planned", "started"]).exists():
                raise forms.ValidationError("Finish or cancel active trips before changing the route.")
        return values
