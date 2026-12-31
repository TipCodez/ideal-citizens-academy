"""Write delivery intents inside the business transaction; never send until it commits."""
from django.db import transaction
from django.db.models import Q

from apps.students.models import Student

from .models import Delivery
from .recipients import account_email, address, family, notice_addresses, student_email


def _rows(kind, school_id, source, emails, *, student_id=0, version=""):
    for email in sorted(emails):
        if email:
            yield Delivery(kind=kind, school_id=school_id, source_id=source.pk,
                           student_id=student_id, version=version, email=email)


def _enqueue(rows):
    from .worker import schedule

    batch = list(rows)
    if batch:
        Delivery.objects.bulk_create(batch, ignore_conflicts=True, batch_size=250)
        transaction.on_commit(schedule, robust=True)


def notify_request(update):
    ticket = update.ticket
    student = ticket.student
    if student.user_id == ticket.created_by_id and student.school_id == ticket.school_id:
        _enqueue(_rows("support", ticket.school_id, update, [student_email(student, "email_support")],
                       student_id=student.pk))


def notify_notice(notice):
    _enqueue(_rows("notice", notice.school_id, notice, notice_addresses(notice)))


def notify_offer(offer):
    application = offer.application
    _enqueue(_rows("offer", application.school_id, offer, [address(application.guardian_email)]))


def notify_account(user, *, temporary=False):
    if not user.school_id or user.role not in ("parent", "student"):
        return
    email = account_email(user, user.school_id, user.role)
    kind = "access" if temporary else "account"
    version = user.temporary_password_expires_at.isoformat() if temporary else ""
    _enqueue(_rows(kind, user.school_id, user, [email], version=version))


def _families(school_id):
    return Student.objects.filter(school_id=school_id).select_related("user__student_preferences").prefetch_related(
        "guardian_links__guardian__user"
    )


def notify_family(kind, source, student_id):
    student = _families(source.school_id).get(pk=student_id)
    version = source.published_at.isoformat() if kind == "report" else ""
    _enqueue(_rows(kind, source.school_id, source, family(student, kind),
                   student_id=student.pk, version=version))


def notify_invoices(school, invoices):
    if not invoices:
        return
    by_student = {invoice.student_id: invoice for invoice in invoices}
    students = _families(school.pk).filter(pk__in=by_student)
    _enqueue(row for student in students for row in _rows(
        "invoice", school.pk, by_student[student.pk], family(student, "invoice"), student_id=student.pk,
    ))


def notify_assessment(assessment):
    scores = assessment.scores.filter(Q(score__isnull=False) | Q(is_absent=True))
    students = _families(assessment.school_id).filter(pk__in=scores.values("student_id"))
    _enqueue(row for student in students for row in _rows(
        "assessment", assessment.school_id, assessment, family(student, "assessment"),
        student_id=student.pk, version=assessment.published_at.isoformat(),
    ))
