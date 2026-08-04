from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.organisations.models import TimeStampedModel


class FeeStructure(TimeStampedModel):
    class Category(models.TextChoices):
        TUITION = "tuition", "Tuition"
        ADMISSION = "admission", "Admission"
        EXAMINATION = "examination", "Examination"
        BOOKS = "books", "Books and learning materials"
        MEALS = "meals", "Meals"
        TRANSPORT = "transport", "Transport"
        UNIFORM = "uniform", "Uniform"
        ACTIVITY = "activity", "Activity"
        OTHER = "other", "Other"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="fee_structures")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="fee_structures")
    classroom = models.ForeignKey(
        "academics.ClassRoom", on_delete=models.PROTECT, related_name="fee_structures", null=True, blank=True,
        help_text="Leave blank to apply this fee to every class in the school.",
    )
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.TUITION)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    due_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["term", "classroom__name", "category", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["school", "term", "name"],
                condition=models.Q(classroom__isnull=True),
                name="unique_schoolwide_term_fee_name",
            ),
            models.UniqueConstraint(
                fields=["school", "term", "classroom", "name"],
                condition=models.Q(classroom__isnull=False),
                name="unique_class_term_fee_name",
            ),
        ]
        indexes = [models.Index(fields=["school", "term", "is_active"])]

    def __str__(self):
        scope = self.classroom.name if self.classroom_id else "All classes"
        return f"{self.name} - {scope} ({self.term})"

    def clean(self):
        errors = {}
        if self.term_id and self.school_id and self.term.academic_year.school_id != self.school_id:
            errors["term"] = "Term must belong to the selected school."
        if self.classroom_id and self.school_id and self.classroom.school_id != self.school_id:
            errors["classroom"] = "Class must belong to the selected school."
        if self.amount is not None and self.amount <= 0:
            errors["amount"] = "Fee amount must be greater than zero."
        if self.term_id and self.due_date and self.due_date < self.term.start_date:
            errors["due_date"] = "Due date cannot be before the term starts."
        if errors:
            raise ValidationError(errors)


class Invoice(TimeStampedModel):
    class Status(models.TextChoices):
        ISSUED = "issued", "Issued"
        PART_PAID = "part_paid", "Part paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="invoices")
    invoice_number = models.CharField(max_length=32)
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="invoices")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="invoices")
    classroom = models.ForeignKey("academics.ClassRoom", on_delete=models.PROTECT, related_name="invoices")
    issued_on = models.DateField()
    due_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ISSUED)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-issued_on", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["school", "invoice_number"], name="unique_school_invoice_number"),
            models.UniqueConstraint(fields=["student", "term"], name="unique_student_term_invoice"),
        ]
        indexes = [
            models.Index(fields=["school", "term", "status"]),
            models.Index(fields=["school", "due_date", "status"]),
        ]

    def __str__(self):
        return f"{self.invoice_number} - {self.student.full_name}"

    def clean(self):
        errors = {}
        related = [
            ("student", self.student_id and self.student.school_id),
            ("term", self.term_id and self.term.academic_year.school_id),
            ("classroom", self.classroom_id and self.classroom.school_id),
        ]
        for field, school_id in related:
            if school_id and self.school_id and school_id != self.school_id:
                errors[field] = f"{field.title()} must belong to the selected school."
        if self.due_date and self.issued_on and self.due_date < self.issued_on:
            errors["due_date"] = "Due date cannot be earlier than the issue date."
        if errors:
            raise ValidationError(errors)

    @property
    def total_amount(self):
        return sum((item.amount for item in self.lines.all()), Decimal("0.00"))

    @property
    def amount_paid(self):
        return sum((item.amount for item in self.payments.all()), Decimal("0.00"))

    @property
    def balance_due(self):
        return max(self.total_amount - self.amount_paid, Decimal("0.00"))

    @property
    def is_overdue(self):
        from django.utils import timezone

        return self.status in {self.Status.ISSUED, self.Status.PART_PAID} and self.due_date < timezone.localdate()

    def refresh_status(self):
        if self.status == self.Status.VOID:
            return
        paid = self.amount_paid
        total = self.total_amount
        if total and paid >= total:
            self.status = self.Status.PAID
        elif paid > 0:
            self.status = self.Status.PART_PAID
        else:
            self.status = self.Status.ISSUED


class InvoiceLine(TimeStampedModel):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    fee_structure = models.ForeignKey(
        FeeStructure, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoice_lines"
    )
    description = models.CharField(max_length=160)
    detail = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.description}: {self.amount}"

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError({"amount": "Invoice line amount must be greater than zero."})


class Payment(TimeStampedModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        MOBILE_MONEY = "mobile_money", "Mobile money"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CARD = "card", "Card"
        CHEQUE = "cheque", "Cheque"

    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="payments")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    receipt_number = models.CharField(max_length=32)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=20, choices=Method.choices)
    paid_on = models.DateField()
    reference = models.CharField(max_length=80, blank=True)
    note = models.CharField(max_length=255, blank=True)
    received_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="received_payments")

    class Meta:
        ordering = ["-paid_on", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["school", "receipt_number"], name="unique_school_receipt_number"),
            models.UniqueConstraint(
                fields=["school", "reference"], condition=~models.Q(reference=""), name="unique_school_payment_reference"
            ),
        ]
        indexes = [models.Index(fields=["school", "paid_on", "method"])]

    def __str__(self):
        return f"{self.receipt_number} - {self.amount}"

    def clean(self):
        errors = {}
        if self.invoice_id and self.school_id and self.invoice.school_id != self.school_id:
            errors["invoice"] = "Invoice must belong to the selected school."
        if self.received_by_id and self.school_id and not self.received_by.is_superuser:
            if self.received_by.school_id != self.school_id:
                errors["received_by"] = "Payment receiver must belong to the invoice school."
        if self.amount is not None and self.amount <= 0:
            errors["amount"] = "Payment amount must be greater than zero."
        if self.invoice_id:
            if self.invoice.status == Invoice.Status.VOID:
                errors["invoice"] = "Payments cannot be recorded against a void invoice."
            elif self.amount is not None and self.amount > self.invoice.balance_due:
                errors["amount"] = f"Payment cannot exceed the outstanding balance of {self.invoice.balance_due}."
        if errors:
            raise ValidationError(errors)


class ExpenseCategory(TimeStampedModel):
    school = models.ForeignKey("organisations.School", on_delete=models.CASCADE, related_name="expense_categories")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="unique_school_expense_category"),
        ]

    def __str__(self):
        return self.name


class Expense(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Awaiting approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PAID = "paid", "Paid"

    school = models.ForeignKey("organisations.School", on_delete=models.PROTECT, related_name="expenses")
    expense_number = models.CharField(max_length=32)
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="expenses")
    vendor = models.CharField(max_length=150)
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    expense_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    review_note = models.CharField(max_length=255, blank=True)
    payment_method = models.CharField(max_length=20, choices=Payment.Method.choices, blank=True)
    payment_reference = models.CharField(max_length=80, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    payment_note = models.CharField(max_length=255, blank=True)
    submitted_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="submitted_expenses", null=True, blank=True
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="reviewed_expenses", null=True, blank=True
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="paid_expenses", null=True, blank=True
    )
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-expense_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["school", "expense_number"], name="unique_school_expense_number"),
            models.UniqueConstraint(
                fields=["school", "payment_reference"],
                condition=~models.Q(payment_reference=""),
                name="unique_school_expense_payment_reference",
            ),
        ]
        indexes = [
            models.Index(fields=["school", "status", "expense_date"]),
            models.Index(fields=["school", "category", "expense_date"]),
        ]

    def __str__(self):
        return f"{self.expense_number} - {self.vendor}"

    def clean(self):
        errors = {}
        if self.category_id and self.school_id and self.category.school_id != self.school_id:
            errors["category"] = "Expense category must belong to the selected school."
        if self.amount is not None and self.amount <= 0:
            errors["amount"] = "Expense amount must be greater than zero."
        if self.status == self.Status.PAID:
            if not self.payment_method:
                errors["payment_method"] = "Payment method is required for a paid expense."
            if not self.paid_on:
                errors["paid_on"] = "Payment date is required for a paid expense."
        if errors:
            raise ValidationError(errors)

    @property
    def is_editable(self):
        return self.status in {self.Status.DRAFT, self.Status.REJECTED}
