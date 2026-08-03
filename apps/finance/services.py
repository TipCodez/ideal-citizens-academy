from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.organisations.models import School
from apps.students.models import Enrollment

from .models import FeeStructure, Invoice, InvoiceLine, Payment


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
    created = skipped = 0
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
        sequence += 1
        created += 1
    return created, skipped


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
    return payment
