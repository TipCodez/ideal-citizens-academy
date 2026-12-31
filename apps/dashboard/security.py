from functools import partial

from django import forms
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from apps.accounts import recovery_mail
from apps.accounts.models import User
from apps.audit.utils import log_action
from apps.notifications.recipients import address
from apps.students.models import EmailChange

from .models import StudentPreferences
from .student import portal_learner


class PreferencesForm(forms.ModelForm):
    class Meta:
        model = StudentPreferences
        fields = ("email_notices", "email_results", "email_support",
                  "show_learning", "show_attendance", "show_payments")
        labels = {
            "email_notices": "Email me announcements and events",
            "email_results": "Email me when grades or reports are published",
            "email_support": "Email me when staff reply to requests",
            "show_learning": "Show homework and timetable alerts",
            "show_attendance": "Show attendance alerts",
            "show_payments": "Show payment alerts",
        }


class EndSessionsForm(forms.Form):
    current_password = forms.CharField(strip=False, widget=forms.PasswordInput(
        attrs={"class": "ica-input", "autocomplete": "current-password"}))


class ChangePassword(PasswordChangeForm):
    def clean_new_password1(self):
        value = self.cleaned_data["new_password1"]
        if value == self.cleaned_data.get("old_password"):
            raise forms.ValidationError("Choose a different password.")
        return value


def security_notice(user, description):
    email = address(user.email)
    if not email or not recovery_mail.configured():
        return
    text = f"{description} If this was not you, contact your school office immediately."
    transaction.on_commit(partial(recovery_mail.queue_private, email, "Student portal security update",
                                  text, format_html("<p>{}</p>", text)), robust=True)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@transaction.atomic
def settings_page(request):
    post = request.method == "POST"
    user = request.user
    if post:
        user = get_object_or_404(User.objects.select_for_update(), pk=user.pk)
        if user.password != request.user.password or user.session_generation != request.user.session_generation:
            logout(request)
            return redirect("accounts:login")
    learner = portal_learner(user)
    action = request.POST.get("action") if post else None
    password = ChangePassword(user, request.POST if action == "password" else None)
    sessions = EndSessionsForm(request.POST if action == "sessions" else None)
    for field in password.fields.values():
        field.widget.attrs["class"] = "ica-input"
    prefs = StudentPreferences.objects.filter(account=user).first() or StudentPreferences(account=user)
    preferences = PreferencesForm(request.POST if action == "preferences" else None, instance=prefs)
    if password.is_valid():
        password.save(commit=False)
        user.save(update_fields=["password", "updated_at"])
        update_session_auth_hash(request, user)
        EmailChange.objects.filter(account=user).delete()
        log_action(user, "update", user, "Student changed account password.")
        security_notice(user, "Your student portal password was changed.")
        messages.success(request, "Password updated. Other devices have been signed out.")
        return redirect("dashboard:security")
    if sessions.is_valid():
        if user.check_password(sessions.cleaned_data["current_password"]):
            user.session_generation += 1
            user.save(update_fields=["session_generation", "updated_at"])
            request.session.cycle_key()
            request.session["portal_generation"] = user.session_generation
            log_action(user, "update", user, "Student signed out other sessions.")
            security_notice(user, "Other student portal sessions were signed out.")
            messages.success(request, "Other devices will need to sign in again.")
        else:
            messages.error(request, "Enter your current password to sign out other devices.")
        return redirect("dashboard:security")
    if preferences.is_valid():
        preferences.save()
        log_action(user, "update", user, "Student updated notification preferences.")
        messages.success(request, "Notification preferences saved.")
        return redirect("dashboard:security")
    return render(request, "dashboard/security.html", {
        "learner": learner, "access_pending": not learner,
        "password": password, "sessions": sessions, "preferences": preferences,
        "history": user.audit_actions.filter(action__in=["login", "logout"])[:10],
    })
