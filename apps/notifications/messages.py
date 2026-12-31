"""Resolve committed records and re-check eligibility, including delayed retries."""
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.admissions.models import AdmissionOffer
from apps.assessments.models import Assessment, ReportCard
from apps.finance.models import Invoice, Payment
from apps.students.models import Student

from .models import Notice
from .recipients import account_email, address, family, notice_addresses, student_email


def message_for(item):
    """Return subject, content and sign-in path, or None for a withdrawn delivery."""
    school = item.school
    if not school.is_active:
        return
    kind = item.kind
    source = {"pk": item.source_id, "school": school}
    home = reverse("dashboard:home")
    if kind == "notice":
        notice = Notice.objects.get(**source, published_at__isnull=False)
        if not notice_addresses(notice, only=item.email):
            return
        body = notice.body
        if notice.kind == Notice.Kind.EVENT:
            if notice.event_at <= timezone.now():
                return
            when = timezone.localtime(notice.event_at).strftime("%A, %d %B %Y at %H:%M %Z")
            body = f"When: {when}\nWhere: {notice.venue}\n\n{body}"
        return (f"{notice.get_kind_display()}: {notice.title}", body,
                reverse("notifications:detail", args=[notice.pk]))
    if kind == "offer":
        offer = AdmissionOffer.objects.select_related("application").get(
            pk=item.source_id, application__school=school, application__status="approved",
            accepted_at__isnull=True, expires_on__gte=timezone.localdate(),
        )
        if address(offer.application.guardian_email) == item.email:
            return ("Admission offer",
                    f"Your application has been approved. Offer reference: {offer.reference}.\n"
                    f"Please contact the admissions office by {offer.expires_on:%d %B %Y} "
                    "to review the conditions and accept the offer.", "")
        return
    if kind in ("account", "access"):
        user = User.objects.get(**source, role__in=["parent", "student"])
        if account_email(user, school.pk, user.role) != item.email:
            return
        if kind == "access":
            expires = user.temporary_password_expires_at
            if (not user.must_change_password or user.temporary_password_expired or
                    not expires or expires.isoformat() != item.version):
                return
            return ("Temporary portal access issued",
                    "The school has issued a temporary password. Collect it directly from the school "
                    "and change it when signing in. If you did not request this, contact the school immediately.", home)
        return (f"{user.get_role_display()} portal account",
                "Your school portal account has been set up. Sign in with your school credentials. "
                "If you have not received a temporary password, contact the school office. "
                "Never share your password or verification code.", home)

    student = Student.objects.select_related("user").prefetch_related(
        "guardian_links__guardian__user"
    ).get(pk=item.student_id, school=school)
    if kind == "support":
        from apps.dashboard.models import RequestUpdate

        update = RequestUpdate.objects.select_related("ticket").get(
            pk=item.source_id, staff_reply=True, ticket__student=student, ticket__school=school,
            ticket__created_by_id=student.user_id,
        )
        if student_email(student, "email_support") != item.email:
            return
        return (f"School request {update.ticket} updated",
                "The school has responded to your request. Sign in to read the response.",
                reverse("dashboard:request_detail", args=[update.ticket_id]))
    if item.email not in family(student, kind):
        return
    if kind == "admission" and student.pk == item.source_id:
        return ("Admission confirmed",
                f"Admission is confirmed for {student.full_name}.\nAdmission number: {student.admission_number}.\n"
                "Please contact the school office for your first sign-in and enrolment details.", home)
    if kind == "invoice":
        invoice = Invoice.objects.exclude(status="void").get(**source, student=student)
        return ("School fee invoice",
                f"Invoice {invoice.invoice_number} for {student.full_name}\n"
                f"Total: {school.currency} {invoice.total_amount:,.2f}\nDue: {invoice.due_date:%d %B %Y}\n"
                "Sign in to check the current balance.",
                reverse("finance:invoice_detail", args=[invoice.pk]))
    if kind == "receipt":
        payment = Payment.objects.exclude(invoice__status="void").get(
            **source, invoice__school=school, invoice__student=student,
        )
        return ("Fee payment receipt",
                f"Payment received for {student.full_name}.\nReceipt: {payment.receipt_number}\n"
                f"Paid: {school.currency} {payment.amount:,.2f} on {payment.paid_on:%d %B %Y}\n"
                f"Balance after this payment: {school.currency} {payment.balance_after:,.2f}",
                reverse("finance:receipt_detail", args=[payment.pk]))
    if kind == "assessment":
        record = Assessment.objects.get(**source, status="published", scores__student=student)
        title = f"Results for {record.title}"
        detail = reverse("assessments:assessment_detail", args=[record.pk])
    elif kind == "report":
        record = ReportCard.objects.select_related("term").get(**source, status="published", student=student)
        title = f"Report card for {record.term.name}"
        detail = reverse("assessments:report_detail", args=[record.pk])
    else:
        return
    if record.published_at and record.published_at.isoformat() == item.version:
        path = reverse("dashboard:results") if item.email == student_email(student) else detail
        return (f"{title} now available", "Sign in to your school portal to view the published results.", path)
