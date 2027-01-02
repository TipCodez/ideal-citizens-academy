"""Student-managed contact information and private profile photos."""
import secrets
from datetime import timedelta
from io import BytesIO

from django import forms
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.html import format_html
from PIL import Image, ImageOps

from apps.accounts import recovery_mail
from apps.accounts.models import User
from apps.audit.utils import log_action
from apps.students.models import EmailChange, StudentPortrait


def clean_portrait(upload, *, max_side=512):
    if not upload:
        return
    if upload.size > 3 * 1024 * 1024:
        raise forms.ValidationError("Select a picture smaller than 3 MB.")
    try:
        with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 16_000_000:
                raise forms.ValidationError("Select a picture under 16 megapixels.")
            image.thumbnail((max_side, max_side))
            portrait = ImageOps.exif_transpose(image).convert("RGB")
            output = BytesIO()
            portrait.save(output, "JPEG", quality=85)
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise forms.ValidationError("Select a valid JPEG, PNG or WebP picture.")


class ContactForm(forms.Form):
    phone = forms.RegexField(
        regex=r"^\+?[0-9 ()-]{7,30}$", max_length=30, required=False, label="Phone number",
        widget=forms.TextInput(attrs={"type": "tel", "class": "ica-input", "autocomplete": "tel"}),
    )
    address = forms.CharField(max_length=255, required=False, label="Home address",
                              widget=forms.TextInput(attrs={"class": "ica-input", "autocomplete": "street-address"}))
    photo = forms.FileField(required=False, label="New profile picture",
                            help_text="JPEG, PNG or WebP. Maximum 3 MB and 16 megapixels.",
                            widget=forms.FileInput(attrs={"class": "ica-input", "accept": "image/jpeg,image/png,image/webp"}))

    def clean_photo(self):
        return clean_portrait(self.cleaned_data["photo"])

    def save(self, user, student):
        user.phone = self.cleaned_data["phone"]
        user.save(update_fields=["phone", "updated_at"])
        student.address = self.cleaned_data["address"]
        student.save(update_fields=["address", "updated_at"])
        if self.cleaned_data["photo"]:
            StudentPortrait.objects.update_or_create(
                student=student, defaults={"image": self.cleaned_data["photo"]}
            )
        log_action(user, "update", student, "Student updated contact details or portrait.")


class EmailForm(forms.Form):
    email = forms.EmailField(max_length=254, label="New email address", widget=forms.EmailInput(
        attrs={"class": "ica-input", "autocomplete": "email", "autocapitalize": "none"}))
    password = forms.CharField(strip=False, label="Current password", widget=forms.PasswordInput(
        attrs={"class": "ica-input", "autocomplete": "current-password"}))


class VerifyForm(forms.Form):
    code = forms.RegexField(regex=r"^[0-9]{6}$", label="6-digit verification code",
                            error_messages={"invalid": "Enter all six digits."},
                            widget=forms.TextInput(attrs={
                                "class": "ica-input", "inputmode": "numeric", "autocomplete": "one-time-code",
                                "maxlength": 6, "pattern": "[0-9]{6}",
                            }))


def _available(email):
    return not User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists()


def _digest(user, change, code):
    state = f"{user.pk}:{user.get_session_auth_hash()}:{user.email}:{change.address}:{change.requested_at}:{code}"
    return salted_hmac("student.email.change", state, algorithm="sha256").hexdigest()


def request_change(user, change, form):
    now = timezone.now()
    email = form.cleaned_data["email"].lower()
    if not user.check_password(form.cleaned_data["password"]):
        form.add_error("password", "Enter your current password.")
    elif not _available(email):
        form.add_error("email", "Choose a different personal email address.")
    elif not recovery_mail.configured():
        form.add_error(None, "Email verification is unavailable. Please try again later.")
    elif change and change.requested_at > now - timedelta(minutes=1):
        form.add_error(None, "Wait one minute before requesting another code.")
    elif change and change.window_start > now - timedelta(hours=1) and change.sent >= 5:
        form.add_error(None, "You have reached the hourly limit. Try again later.")
    else:
        change = change or EmailChange(account=user, window_start=now)
        if change.window_start <= now - timedelta(hours=1):
            change.window_start, change.sent = now, 0
        code = f"{secrets.randbelow(1_000_000):06d}"
        change.address, change.requested_at = email, now
        change.attempts, change.sent = 0, change.sent + 1
        change.digest = _digest(user, change, code)
        change.save()
        return email, code


def send_code(email, code):
    text = (f"Your student portal email verification code is {code}. It expires in 15 minutes. "
            "Never share it. If you did not request this change, ignore this email.")
    recovery_mail.queue_private(email, "Verify your student portal email", text, format_html("<p>{}</p>", text))


def verify_change(user, change, form):
    if not change or not change.digest or change.requested_at <= timezone.now() - timedelta(minutes=15):
        form.add_error("code", "Request a new verification code.")
    elif change.attempts >= 5:
        form.add_error("code", "Attempt limit reached. Request another code.")
    elif not constant_time_compare(change.digest, _digest(user, change, form.cleaned_data["code"])):
        change.attempts += 1
        change.save(update_fields=["attempts"])
        form.add_error("code", "Incorrect code. Check the most recent email.")
    elif not _available(change.address):
        form.add_error("code", "This address is no longer available. Choose another.")
    else:
        user.email = change.address
        user.save(update_fields=["email", "updated_at"])
        change.digest = ""
        change.save(update_fields=["digest"])
        log_action(user, "update", user, "Student verified a new portal email.")
        return True
    return False
