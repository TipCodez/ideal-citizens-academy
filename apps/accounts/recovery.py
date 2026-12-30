"""One short-lived password reset, redeemable by email link or a six-digit code."""
import secrets
import uuid
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from apps.audit.utils import log_action
from . import recovery_mail
from .models import PasswordRecovery, User


class EmailForm(forms.Form):
    email = forms.EmailField(max_length=254, label="Account email", widget=forms.EmailInput(attrs={
        "class": "ica-input", "autocomplete": "email", "autofocus": True, "autocapitalize": "none",
    }))


class CodeForm(forms.Form):
    code = forms.RegexField(
        regex=r"^[0-9]{6}$", label="6-digit code", error_messages={"invalid": "Enter all six digits."},
        widget=forms.PasswordInput(attrs={
            "class": "ica-input", "inputmode": "numeric", "autocomplete": "one-time-code",
            "autofocus": True, "maxlength": 6, "pattern": "[0-9]{6}",
        }),
    )


def _eligible(user):
    return (user.is_active and not user.is_suspended and user.has_usable_password() and user.email
            and not User.objects.filter(email__iexact=user.email).exclude(pk=user.pk).exists())


def _digest(user, challenge, code):
    state = f"{challenge.request_id}:{user.get_session_auth_hash()}:{user.last_login}:{user.email}:{code}"
    return salted_hmac("accounts.recovery", state, algorithm="sha256").hexdigest()


@sensitive_variables()
@transaction.atomic
def _request_reset(email):
    # Return an opaque identifier even when no account is eligible.
    dummy = str(uuid.uuid4())
    user = User.objects.select_for_update().filter(email__iexact=email).order_by("pk").first()
    if not user or not _eligible(user):
        return dummy
    challenge, _ = PasswordRecovery.objects.select_for_update().get_or_create(user=user)
    now = timezone.now()
    if challenge.requested_at and now - challenge.requested_at < timedelta(minutes=1):
        return str(challenge.request_id)
    if not challenge.window_start or now - challenge.window_start >= timedelta(hours=1):
        challenge.window_start, challenge.sent = now, 0
    if challenge.sent >= 5:
        return str(challenge.request_id)
    challenge.request_id = uuid.uuid4()
    challenge.sent += 1
    challenge.requested_at, challenge.failures = now, 0
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge.code_digest = _digest(user, challenge, code)
    challenge.save()
    token = default_token_generator.make_token(user)
    path = reverse("accounts:password_reset_link", args=[challenge.request_id])
    # A URL fragment keeps the emailed token out of proxy and web server access logs.
    link = settings.PUBLIC_BASE_URL + path + "#" + token
    transaction.on_commit(lambda: recovery_mail.deliver(user.email, link, code))
    return str(challenge.request_id)


def _locked_pair(identifier):
    # Always acquire locks in user -> request order, including on resends.
    account_id = PasswordRecovery.objects.filter(request_id=identifier).values_list("user_id", flat=True).first()
    if account_id:
        user = User.objects.select_for_update().filter(pk=account_id).first()
        challenge = PasswordRecovery.objects.select_for_update().filter(
            user_id=account_id, request_id=identifier,
            requested_at__gt=timezone.now() - timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT),
        ).first()
        if challenge and user and _eligible(user):
            return user, challenge
    return None, None


def _page(request, step, form=None, **extra):
    return render(request, "accounts/recovery.html", {"step": step, "form": form, **extra})


@never_cache
@require_http_methods(["GET", "POST"])
def password_reset(request):
    form = EmailForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        if not recovery_mail.configured():
            form.add_error(None, "Email recovery is unavailable right now. Please contact the school office.")
        else:
            email = form.cleaned_data["email"]
            request.session.pop("reset_proof", None)
            request.session["reset_request"] = _request_reset(email)
            request.session["reset_email"] = email
            return redirect("accounts:password_reset_code")
    return _page(request, "request", form)


def _authorize(request, identifier, token):
    request.session.cycle_key()
    request.session.pop("reset_request", None)
    request.session.pop("reset_email", None)
    request.session["reset_proof"] = [str(identifier), token]
    return redirect("accounts:password_reset_confirm")


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def password_reset_code(request):
    identifier = request.session.get("reset_request")
    if not identifier:
        return redirect("accounts:password_reset")
    form = CodeForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        user, challenge = _locked_pair(identifier)
        if challenge and challenge.code_digest and challenge.failures < 5:
            if constant_time_compare(challenge.code_digest, _digest(user, challenge, form.cleaned_data["code"])):
                challenge.code_digest = ""
                challenge.save(update_fields=["code_digest"])
                return _authorize(request, identifier, default_token_generator.make_token(user))
            challenge.failures += 1
            challenge.save(update_fields=["failures"])
        form.add_error("code", "That code is incorrect or expired. Try the latest email or request a new one.")
    return _page(request, "code", form, email=request.session.get("reset_email"))


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def password_reset_link(request, identifier):
    if request.method == "GET":
        return _page(request, "link")
    token = request.POST.get("token", "")
    user, challenge = _locked_pair(identifier)
    if not challenge or not default_token_generator.check_token(user, token):
        return _page(request, "expired")
    return _authorize(request, identifier, token)


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def password_reset_confirm(request):
    proof = request.session.get("reset_proof")
    if not proof:
        return _page(request, "expired")
    identifier, token = proof
    user, challenge = _locked_pair(identifier)
    if not challenge or not default_token_generator.check_token(user, token):
        request.session.pop("reset_proof", None)
        return _page(request, "expired")
    form = SetPasswordForm(user, request.POST if request.method == "POST" else None)
    for field in form.fields.values():
        field.widget.attrs["class"] = "ica-input"
    if form.is_valid():
        form.save(commit=False)
        user.must_change_password = False
        user.temporary_password_expires_at = None
        user.save(update_fields=["password", "must_change_password", "temporary_password_expires_at", "updated_at"])
        challenge.requested_at = None
        challenge.code_digest = ""
        challenge.save(update_fields=["requested_at", "code_digest"])
        log_action(user, "update", user, "Password reset completed by email.")
        logout(request)
        return redirect("accounts:password_reset_complete")
    return _page(request, "confirm", form)


@never_cache
@require_http_methods(["GET"])
def password_reset_complete(request):
    return _page(request, "complete")
