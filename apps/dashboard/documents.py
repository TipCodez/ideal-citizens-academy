"""Build private PDF downloads from the same scoped records as the on-screen views."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.assessments.positions import class_position
from apps.audit.utils import log_action
from apps.finance.models import Payment

from . import learning
from .portal import statement_data
from .student import current_class, linked_students, published_results


def pdf(learner, name, reference, groups):
    stream = BytesIO()
    school = learner.school
    doc = SimpleDocTemplate(stream, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40,
                            bottomMargin=50, title=name, author=school.name)
    styles = getSampleStyleSheet()
    styles["Heading1"].textColor = colors.HexColor("#092A48")
    styles["Heading2"].textColor = colors.HexColor("#145893")

    def para(value, style="BodyText"):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), styles[style])

    story = []
    if school.logo:
        try:
            with school.logo.open("rb") as logo:
                story.append(Image(BytesIO(logo.read()), 54, 54, kind="proportional", hAlign="LEFT", lazy=0))
        except (OSError, ValueError):
            pass
    story.extend([para(school.name, "Heading1"), para(name, "Heading2"),
                  para(f"{learner.full_name}  |  Index: {learner.index_number}  |  Admission: {learner.admission_number}"),
                  para(f"{learner.campus.name}  |  Reference: {reference}"), Spacer(1, 14)])
    for title, rows in groups:
        story.append(para(title, "Heading2"))
        for entry in rows:
            if isinstance(entry, str):
                story.append(para(entry))
                continue
            cells = [para(cell) for cell in entry]
            columns = [doc.width * .55, doc.width * .45] if len(cells) == 2 else [doc.width / len(cells)] * len(cells)
            table = Table([cells], colWidths=columns, splitInRow=1)
            table.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), .5, colors.HexColor("#CBD5E1")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]))
            story.append(table)
        story.append(Spacer(1, 10))

    def footer(canvas, document):
        canvas.setFont("Helvetica", 9)
        canvas.drawString(40, 25, f"{reference}  |  Generated {timezone.localdate():%d %b %Y}")
        canvas.drawRightString(A4[0] - 40, 25, f"Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    stream.seek(0)
    return FileResponse(stream, as_attachment=True, filename=f"{reference}.pdf", content_type="application/pdf")


@login_required
@never_cache
@require_GET
def download(request, kind, pk=None):
    learner = get_object_or_404(linked_students(request.user))
    currency = learner.school.currency
    groups = []
    if kind == "report":
        report = get_object_or_404(published_results(learner)[1], pk=pk)
        name = "Term report card"
        groups.append((f"{report.term} | {report.classroom.name}", [
            ("Subject", "Average", "Grade", "Remark"),
            *((r.subject.name, f"{r.average_percentage}%", r.grade or "—", r.remark)
              for r in report.subject_results.all()),
        ]))
        average = report.overall_average
        groups.append(("Summary", [
            ("Average", f"{average}%" if average is not None else "—"),
            ("Class position", class_position(report) or "Pending"),
            ("Attendance", f"{report.attendance_present} present, {report.attendance_late} late, "
             f"{report.attendance_absent} absent, {report.attendance_excused} excused"),
            f"Teacher: {report.teacher_comment or '—'}", f"Headteacher: {report.headteacher_comment or '—'}",
            f"Published by {report.published_by or 'School leadership'} on "
            f"{timezone.localdate(report.published_at) if report.published_at else 'record'}",
        ]))
    elif kind == "transcript":
        name = "Academic transcript | Unofficial student copy"
        for report in published_results(learner)[1].reverse():
            rows = [("Subject", "Average", "Grade", "Remark")]
            rows.extend((r.subject.name, f"{r.average_percentage}%", r.grade or "—", r.remark)
                        for r in report.subject_results.all())
            average = report.overall_average
            rows.append(("Term average", f"{average}%" if average is not None else "No marks", "", ""))
            groups.append((f"{report.term} | {report.classroom.name}", rows))
    elif kind == "receipt":
        payment = get_object_or_404(Payment.objects.select_related("invoice__term__academic_year").exclude(
            invoice__status="void"), pk=pk, school=learner.school, invoice__school=learner.school,
            invoice__student=learner, invoice__term__academic_year__school=learner.school,
            invoice__classroom__school=learner.school)
        name = "Payment receipt"
        groups.append((payment.receipt_number, [
            ("Invoice", payment.invoice.invoice_number), ("Term", str(payment.invoice.term)),
            ("Date paid", payment.paid_on), ("Method", payment.get_method_display()),
            ("Amount received", f"{currency} {payment.amount:,.2f}"),
            ("Balance after this payment", f"{currency} {payment.balance_after:,.2f}"),
        ]))
    elif kind == "statement":
        name = "Fee statement"
        data = statement_data(request, learner)
        for invoice in data["invoices"]:
            entries = [(line.description, f"{currency} {line.amount:,.2f}") for line in invoice.lines.all()]
            entries.extend((f"{p.paid_on} · {p.receipt_number}", f"- {currency} {p.amount:,.2f}")
                           for p in invoice.payments.all())
            entries.append((f"Balance · due {invoice.due_date}", f"{currency} {invoice.balance_due:,.2f}"))
            groups.append((f"{invoice.term} | {invoice.invoice_number}", entries))
        groups.append(("Totals", [(key.title(), f"{currency} {data[key]:,.2f}") for key in ("total", "paid", "balance")]))
    elif kind == "exams":
        name = "Examination timetable"
        for exam in learning.programme(learner).filter(kind="exam", ends__gt=timezone.now()):
            start = timezone.localtime(exam.starts)
            groups.append((f"{exam.subject.name} · {exam.title}", [
                (f"{start:%a %d %b %Y, %H:%M} · {exam.minutes} min", exam.venue),
                f"{exam.classroom.name} | {exam.term}",
                f"Seat: {exam.seats.get(learner.index_number, 'Not assigned')}", exam.instructions,
            ]))
    elif kind == "timetable":
        name = "Weekly timetable"
        for lesson in learning.lessons_for(current_class(learner)):
            groups.append((f"{lesson.get_weekday_display()} · {lesson.start_time:%H:%M} – {lesson.end_time:%H:%M}",
                           [(lesson.subject.name, str(lesson.teacher), lesson.room)]))
    if not groups:
        raise Http404
    reference = f"{kind.upper()}-{learner.index_number}-{pk or timezone.localdate().strftime('%Y%m%d')}"
    response = pdf(learner, name, reference, groups)
    log_action(request.user, "view", learner, f"Downloaded {kind} document.")
    return response
