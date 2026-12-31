from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.organisations.models import School
from apps.notifications.services import notify_family, notify_invoices
from apps.students.models import Enrollment

from .models import Expense, FeeStructure, Invoice, InvoiceLine, Payment


def _next_number(model, school, field_name, prefix):
    latest = model.objects.filter(school=school, **{f"{field_name}__startswith": prefix}).order_by(f"-{field_name}").first()
    sequence = 1
    if latest:
        try:
            sequence = int(getattr(latest, field_name).rsplit("-", 1)[1]) + 1
        except (IndexError, ValueError):
            sequence = model.objects.filter(school=school).count() + 1
    return f"{prefix}-{sequence:05d}"


@transaction.atomic
def generate_invoices(*, term, classroom, actor):
    if term.academic_year.school_id != classroom.school_id:
        raise ValidationError("The term and class must belong to the same school.")
    school = School.objects.select_for_update().get(pk=classroom.school_id)
    if not actor.is_superuser and actor.role != "super_admin" and actor.school_id != school.pk:
        raise ValidationError("You cannot generate invoices for another school.")
    structures = list(FeeStructure.objects.filter(
        school=school, term=term, is_active=True
    ).filter(Q(classroom__isnull=True) | Q(classroom=classroom)))
    if not structures:
        raise ValidationError("Configure at least one active fee for this class and term before generating invoices.")
    enrollments = list(Enrollment.objects.filter(
        academic_year=term.academic_year,
        classroom=classroom,
        status=Enrollment.Status.ACTIVE,
        student__status="active",
    ).select_related("student"))
    if not enrollments:
        raise ValidationError("This class has no active enrolments for the selected academic year.")

    prefix = f"INV-{term.academic_year.start_date.year}"
    next_number = _next_number(Invoice, school, "invoice_number", prefix)
    sequence = int(next_number.rsplit("-", 1)[1])
    invoices = []
    skipped = 0
    for enrollment in enrollments:
        if Invoice.objects.filter(student=enrollment.student, term=term).exists():
            skipped += 1
            continue
        invoice = Invoice.objects.create(
            school=school,
            invoice_number=f"{prefix}-{sequence:05d}",
            student=enrollment.student,
            term=term,
            classroom=classroom,
            issued_on=timezone.localdate(),
            due_date=min(item.due_date for item in structures),
            created_by=actor,
        )
        InvoiceLine.objects.bulk_create([
            InvoiceLine(
                invoice=invoice,
                fee_structure=item,
                description=item.name,
                detail=item.description,
                amount=item.amount,
                created_by=actor,
            )
            for item in structures
        ])
        invoices.append(invoice)
        sequence += 1
    notify_invoices(school, invoices)
    return len(invoices), skipped


@transaction.atomic
def record_payment(*, invoice, amount, method, paid_on, reference, note, actor):
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if not actor.is_superuser and actor.role != "super_admin" and actor.school_id != locked_invoice.school_id:
        raise ValidationError("You cannot record payments for another school.")
    School.objects.select_for_update().get(pk=locked_invoice.school_id)
    prefix = f"RCT-{paid_on.year}"
    receipt_number = _next_number(Payment, locked_invoice.school, "receipt_number", prefix)
    payment = Payment(
        school=locked_invoice.school,
        invoice=locked_invoice,
        receipt_number=receipt_number,
        amount=amount,
        balance_after=locked_invoice.balance_due - amount,
        method=method,
        paid_on=paid_on,
        reference=reference,
        note=note,
        received_by=actor,
        created_by=actor,
    )
    payment.full_clean()
    payment.save()
    locked_invoice.refresh_status()
    locked_invoice.save(update_fields=["status", "updated_at"])
    notify_family("receipt", payment, locked_invoice.student_id)
    return payment


def _check_school_actor(actor, school_id):
    if not actor.is_superuser and actor.role != "super_admin" and actor.school_id != school_id:
        raise ValidationError("You cannot manage expenses for another school.")


@transaction.atomic
def create_expense(*, actor, **values):
    school = School.objects.select_for_update().get(pk=values["school"].pk)
    _check_school_actor(actor, school.pk)
    prefix = f"EXP-{values['expense_date'].year}"
    expense = Expense(
        expense_number=_next_number(Expense, school, "expense_number", prefix),
        created_by=actor,
        status=Expense.Status.DRAFT,
        **values,
    )
    expense.full_clean()
    expense.save()
    return expense


@transaction.atomic
def submit_expense(*, expense, actor):
    item = Expense.objects.select_for_update().get(pk=expense.pk)
    _check_school_actor(actor, item.school_id)
    if item.status not in {Expense.Status.DRAFT, Expense.Status.REJECTED}:
        raise ValidationError("Only draft or rejected expenses can be submitted.")
    item.status = Expense.Status.SUBMITTED
    item.submitted_by = actor
    item.submitted_at = timezone.now()
    item.reviewed_by = None
    item.reviewed_at = None
    item.review_note = ""
    item.save(update_fields=[
        "status", "submitted_by", "submitted_at", "reviewed_by", "reviewed_at", "review_note", "updated_at"
    ])
    return item


@transaction.atomic
def review_expense(*, expense, approved, note, actor):
    item = Expense.objects.select_for_update().get(pk=expense.pk)
    _check_school_actor(actor, item.school_id)
    if not actor.is_superuser and actor.role not in {"super_admin", "admin"}:
        raise ValidationError("Only an administrator can review expenses.")
    if item.status != Expense.Status.SUBMITTED:
        raise ValidationError("Only submitted expenses can be reviewed.")
    if item.created_by_id == actor.pk or item.submitted_by_id == actor.pk:
        raise ValidationError("The person who prepared an expense cannot approve or reject it.")
    if not approved and not note.strip():
        raise ValidationError("Add a reason when rejecting an expense.")
    item.status = Expense.Status.APPROVED if approved else Expense.Status.REJECTED
    item.review_note = note.strip()
    item.reviewed_by = actor
    item.reviewed_at = timezone.now()
    item.save(update_fields=["status", "review_note", "reviewed_by", "reviewed_at", "updated_at"])
    return item


@transaction.atomic
def mark_expense_paid(*, expense, actor, paid_on, payment_method, payment_reference, payment_note):
    item = Expense.objects.select_for_update().get(pk=expense.pk)
    _check_school_actor(actor, item.school_id)
    School.objects.select_for_update().get(pk=item.school_id)
    if item.status != Expense.Status.APPROVED:
        raise ValidationError("Only approved expenses can be marked paid.")
    item.status = Expense.Status.PAID
    item.paid_on = paid_on
    item.payment_method = payment_method
    item.payment_reference = payment_reference.strip()
    item.payment_note = payment_note.strip()
    item.paid_by = actor
    item.paid_at = timezone.now()
    item.full_clean()
    item.save()
    return item
