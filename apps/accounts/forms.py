from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .models import User


class BrandedAuthenticationForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={
            "class": "ica-input", "placeholder": "Username or email", "autofocus": True,
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "ica-input", "placeholder": "Password"})
    )

    def clean(self):
        """Resolve a case-insensitive username or a unique email before authentication."""
        identifier = self.cleaned_data.get("username", "").strip()
        if identifier:
            username_match = User.objects.filter(username__iexact=identifier).first()
            if username_match:
                self.cleaned_data["username"] = username_match.get_username()
            else:
                email_matches = User.objects.filter(email__iexact=identifier).order_by("pk")
                if email_matches.count() == 1:
                    self.cleaned_data["username"] = email_matches.first().get_username()
        return super().clean()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.is_suspended:
            raise ValidationError(
                _("This account is suspended. Contact a school administrator."),
                code="suspended",
            )


class UserForm(forms.ModelForm):
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": "ica-input", "autocomplete": "new-password"}),
        required=False, help_text="Leave blank to keep the current password."
    )
    confirm_password = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"class": "ica-input", "autocomplete": "new-password"}),
        required=False,
    )

    class Meta:
        model = User
        fields = [
            "username", "first_name", "last_name", "email", "phone",
            "role", "school", "campus", "is_active", "is_suspended",
        ]
        widgets = {
            "username": forms.TextInput(attrs={"class": "ica-input"}),
            "first_name": forms.TextInput(attrs={"class": "ica-input"}),
            "last_name": forms.TextInput(attrs={"class": "ica-input"}),
            "email": forms.EmailInput(attrs={"class": "ica-input"}),
            "phone": forms.TextInput(attrs={"class": "ica-input"}),
            "role": forms.Select(attrs={"class": "ica-input"}),
            "school": forms.Select(attrs={"class": "ica-input"}),
            "campus": forms.Select(attrs={"class": "ica-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "is_suspended": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["password"].required = True
            self.fields["confirm_password"].required = True
            self.fields["password"].help_text = "Required for the new user to sign in."
        else:
            self.fields["password"].help_text = "Leave both password fields blank to keep the current password."

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirmation = cleaned_data.get("confirm_password")
        if password and password != confirmation:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif password:
            try:
                validate_password(password, self.instance)
            except ValidationError as error:
                self.add_error("password", error)
        elif confirmation:
            self.add_error("password", "Enter the new password first.")
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        pwd = self.cleaned_data.get("password")
        if pwd:
            user.set_password(pwd)
        elif not user.pk:
            user.set_unusable_password()
        if commit:
            user.save()
        return user
