from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.organisations.models import TimeStampedModel


class RegisterEntry(TimeStampedModel):
    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT)

    class Meta:
        abstract = True
        ordering = ["-pk"]


class StaffRecord(RegisterEntry):
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    staff_number = models.CharField(max_length=32)
    job_title = models.CharField(max_length=100)
    department = models.CharField(max_length=80)
    joined_on = models.DateField()
    contract_end = models.DateField(blank=True, null=True, help_text="Leave blank for ongoing employment.")
    status = models.CharField(max_length=16, default="onboarding", choices=[
        ("onboarding", "Onboarding"), ("active", "Active"), ("ended", "Ended"),
    ])

    class Meta(RegisterEntry.Meta):
        unique_together = [("school", "staff_number"), ("school", "employee")]


class Leave(RegisterEntry):
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="leave_requests")
    category = models.CharField(max_length=20, choices=[
        ("annual", "Annual"), ("personal", "Personal"), ("study", "Study"), ("other", "Other"),
    ])
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=12, default="pending", choices=[
        ("pending", "Pending"), ("approved", "Approved"), ("declined", "Declined"),
        ("cancelled", "Cancelled"),
    ])
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    reviewed_at = models.DateTimeField(null=True)

    class Meta(RegisterEntry.Meta):
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="leave_dates_in_order")
        ]


class Book(RegisterEntry):
    accession = models.CharField("Accession number", max_length=32)
    title = models.CharField(max_length=160)
    author = models.CharField(max_length=120)
    shelf = models.CharField(max_length=40, blank=True)

    class Meta(RegisterEntry.Meta):
        unique_together = [("school", "accession")]

    def __str__(self):
        return f"{self.accession} · {self.title}"


class Loan(RegisterEntry):
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name="loans")
    borrower = models.ForeignKey("students.Student", on_delete=models.PROTECT)
    due_on = models.DateField()
    returned_at = models.DateTimeField(null=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta(RegisterEntry.Meta):
        constraints = [
            models.UniqueConstraint(fields=["book"], condition=Q(returned_at__isnull=True), name="one_open_loan_per_copy")
        ]


class Item(RegisterEntry):
    code = models.CharField("Item code", max_length=32)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=24, help_text="For example, boxes or pieces.")
    reorder_level = models.PositiveIntegerField(default=0)
    balance = models.PositiveIntegerField(default=0, editable=False)

    class Meta(RegisterEntry.Meta):
        unique_together = [("school", "code")]

    def __str__(self):
        return f"{self.code} · {self.name} ({self.balance} {self.unit})"


class Movement(RegisterEntry):
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="movements")
    direction = models.CharField(max_length=8, choices=[("receive", "Receive"), ("issue", "Issue")])
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    reference = models.CharField("Delivery or issue reference", max_length=60)
    balance_after = models.PositiveIntegerField(editable=False)

    class Meta(RegisterEntry.Meta):
        unique_together = [("item", "direction", "reference")]


class Route(RegisterEntry):
    name = models.CharField("Route name", max_length=100)
    stops = models.CharField("Stops in order", max_length=240)

    class Meta(RegisterEntry.Meta):
        unique_together = [("school", "name")]

    def __str__(self):
        return self.name


class Vehicle(RegisterEntry):
    registration = models.CharField("Registration number", max_length=24)
    seats = models.PositiveSmallIntegerField("Passenger seats", validators=[MinValueValidator(1)])

    class Meta(RegisterEntry.Meta):
        unique_together = [("school", "registration")]

    def __str__(self):
        return f"{self.registration} · {self.seats} seats"


class Trip(RegisterEntry):
    route = models.ForeignKey(Route, on_delete=models.PROTECT)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="driver_trips")
    departure = models.DateTimeField()
    arrival = models.DateTimeField("Expected arrival")
    status = models.CharField(max_length=12, default="planned", choices=[
        ("planned", "Planned"), ("started", "In transit"), ("completed", "Completed"), ("cancelled", "Cancelled"),
    ])
    passengers = models.ManyToManyField("students.Student", related_name="trips")


class Appointment(RegisterEntry):
    service = models.CharField(max_length=16, choices=[("nurse", "Clinic"), ("counsellor", "Counselling")])
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT)
    scheduled_at = models.DateTimeField("Appointment time", default=timezone.now)
    status = models.CharField(max_length=16, default="scheduled", choices=[
        ("scheduled", "Scheduled"), ("seen", "Seen"), ("referred", "Referred"),
        ("missed", "Missed"), ("cancelled", "Cancelled"),
    ])
    follow_up_of = models.OneToOneField("self", null=True, on_delete=models.PROTECT, related_name="follow_up")

    class Meta(RegisterEntry.Meta):
        ordering = ["scheduled_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["created_by", "scheduled_at"], condition=Q(status="scheduled"),
                name="unique_practitioner_slot",
            ),
        ]
