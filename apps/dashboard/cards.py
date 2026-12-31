"""Staff-issued student cards. The verification URL carries no personal data."""
import uuid
from base64 import b64encode
from io import BytesIO

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from apps.accounts.permissions import SCHOOL_LEADERSHIP_ROLES, has_role, role_required
from apps.audit.utils import log_action
from apps.students.models import Student

from .models import StudentCard
from .profile import clean_portrait
from .student import account_only, current_class, portal_learner


class IssueForm(forms.Form):
    official = forms.FileField(label="School-approved portrait",
                               widget=forms.FileInput(attrs={"class": "ica-input", "accept": "image/jpeg,image/png,image/webp"}),
                               help_text="Use a verified school photo, up to 3 MB.")
    valid_until = forms.DateField(widget=forms.DateInput(attrs={"type": "date", "class": "ica-input"}))
    confirmed = forms.BooleanField(label="I verified this student's identity and photograph.")

    def clean_official(self):
        return clean_portrait(self.cleaned_data["official"])


def _cards():
    return StudentCard.objects.select_related("student__school", "student__campus",
                                              "enrollment__academic_year", "enrollment__classroom")


@role_required(*SCHOOL_LEADERSHIP_ROLES)
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def issue(request, pk):
    students = Student.objects.filter(school__is_active=True)
    if not has_role(request.user, "super_admin"):
        students = students.filter(school_id=request.user.school_id)
    post = request.method == "POST"
    student = get_object_or_404(students.select_for_update() if post else students, pk=pk)
    enrollment = current_class(student)
    existing = _cards().filter(student=student).first()
    if post and request.POST.get("revision") != (str(existing.token) if existing else "new"):
        messages.warning(request, "Card status changed. Review the current card before continuing.")
        return redirect("dashboard:issue_card", pk=pk)
    if post and request.POST.get("action") == "revoke":
        if existing and not existing.revoked_at:
            existing.revoked_at = timezone.now()
            existing.token = uuid.uuid4()
            existing.save(update_fields=["revoked_at", "token", "updated_at"])
            log_action(request.user, "update", student, "Revoked student ID.")
            messages.success(request, "Card revoked. Its verification link no longer works.")
        return redirect("dashboard:issue_card", pk=pk)
    eligible = bool(enrollment and student.index_number and student.status == "active" and student.campus.is_active)
    form = IssueForm(request.POST if post else None, request.FILES if post else None,
                     initial={"valid_until": enrollment.academic_year.end_date if enrollment else None})
    if eligible and post and request.POST.get("action") == "issue" and form.is_valid():
        expiry = form.cleaned_data["valid_until"]
        if not timezone.localdate() <= expiry <= enrollment.academic_year.end_date:
            form.add_error("valid_until", "Choose a date from today through the end of the active academic year.")
        else:
            StudentCard.objects.update_or_create(student=student, defaults={
                "enrollment": enrollment, "valid_until": expiry, "created_by": request.user,
                "official_photo": form.cleaned_data["official"], "revoked_at": None, "token": uuid.uuid4(),
            })
            log_action(request.user, "approve", student, "Issued student ID with verified portrait.")
            messages.success(request, "Student ID issued. Any previous card is now invalid.")
            return redirect("dashboard:issue_card", pk=pk)
    return render(request, "dashboard/issue_card.html", {
        "student": student, "form": form, "card": existing, "eligible": eligible,
        "portrait": b64encode(existing.official_photo).decode() if existing else "",
    })


def _qr(card):
    url = settings.PUBLIC_BASE_URL + reverse("dashboard:verify_card", args=[card.token])
    code = QrCodeWidget(url, barWidth=128, barHeight=128)
    drawing = Drawing(128, 128)
    drawing.add(code)
    return drawing


@login_required
@never_cache
@require_GET
def identity(request, download=False):
    learner = portal_learner(request.user)
    if not learner:
        if download:
            raise Http404
        return account_only(request)
    card = _cards().filter(student=learner).first()
    if not card or not card.valid:
        if download:
            raise Http404
        return render(request, "dashboard/card.html", {"learner": learner})
    qr = _qr(card)
    if download:
        return _download(request, learner, card, qr)
    return render(request, "dashboard/card.html", {
        "learner": learner, "card": card, "portrait": b64encode(card.official_photo).decode(),
        "qr": b64encode(renderSVG.drawToString(qr).encode("utf-8")).decode(),
    })


def _download(request, student, card, qr):
    stream = BytesIO()
    doc = Canvas(stream, pagesize=(500, 270))
    doc.setTitle("Student ID")
    doc.setFillColorRGB(.04, .17, .28)
    doc.rect(0, 202, 500, 68, fill=1, stroke=0)
    doc.setFillColorRGB(1, 1, 1)

    def line(text, x, y, width, size):
        doc.setFont("Helvetica-Bold", min(size, size * width / max(1, doc.stringWidth(text, "Helvetica-Bold", size))))
        doc.drawString(x, y, text)

    line(student.school.name, 20, 239, 460, 20)
    line("STUDENT IDENTIFICATION", 20, 216, 460, 11)
    doc.setFillColorRGB(.04, .17, .28)
    doc.drawImage(ImageReader(BytesIO(card.official_photo)), 20, 64, 104, 125, preserveAspectRatio=True)
    line(student.full_name, 135, 166, 210, 16)
    line(student.index_number, 135, 139, 210, 16)
    line(card.enrollment.classroom.name, 135, 116, 210, 13)
    line(student.campus.name, 135, 95, 210, 13)
    line(f"Valid until {card.valid_until:%d %b %Y}", 135, 69, 210, 12)
    line(f"Card {card.card_number}", 135, 48, 210, 11)
    renderPDF.draw(qr, doc, 358, 59)
    line("Scan to verify current validity. Report lost cards to the school office.", 20, 23, 460, 11)
    doc.save()
    stream.seek(0)
    log_action(request.user, "export", student, "Downloaded student ID.")
    return FileResponse(stream, as_attachment=True, filename="student-id.pdf", content_type="application/pdf")


@never_cache
@require_GET
def verify(request, token):
    card = _cards().defer("official_photo").filter(token=token).first()
    valid = card and card.valid
    response = render(request, "dashboard/verify_card.html", {
        "school": card.student.school.name if valid else "",
        "card_number": card.card_number if valid else "",
        "expiry": card.valid_until if valid else None,
    }, status=200 if valid else 404)
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
