from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.students.models import Student
from .models import Role, User


class BrandedAuthenticationForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={
            "class": "ica-input", "placeholder": "Admission number, username or email", "autofocus": True,
        })
    )
    password = forms.CharField(
        strip=False, widget=forms.PasswordInput(attrs={
            "class": "ica-input", "placeholder": "Password", "autocomplete": "current-password",
        })
    )

    def clean(self):
        """Resolve a case-insensitive username or a unique email before authentication."""
        identifier = self.cleaned_data.get("username", "").strip()
        if identifier:
            matches = list(User.objects.filter(username__iexact=identifier)[:2])
            if len(matches) > 1:
                raise self.get_invalid_login_error()
            if matches:
                self.cleaned_data["username"] = matches[0].get_username()
            else:
                email_matches = User.objects.filter(email__iexact=identifier).order_by("pk")
                if email_matches.count() == 1:
                    self.cleaned_data["username"] = email_matches.first().get_username()
        return super().clean()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.temporary_password_expired:
            raise ValidationError("Your temporary password expired. Use Forgot password or contact the school office.")
        if user.is_suspended:
            raise ValidationError(
                _("This account is suspended. Contact a school administrator."),
                code="suspended",
            )


class FirstPasswordForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Temporary password"
        for field in self.fields.values():
            field.widget.attrs["class"] = "ica-input"

    def clean_new_password1(self):
        value = self.cleaned_data["new_password1"]
        if value == self.cleaned_data.get("old_password"):
            raise ValidationError("Choose a password different from the temporary password.")
        return value


class UserForm(forms.ModelForm):
    admission_number = forms.CharField(
        required=False, max_length=30, label="Student admission number",
        widget=forms.TextInput(attrs={"class": "ica-input", "autocomplete": "off"}),
        help_text="Students only. Verify their identity before connecting an existing record. "
                  "Leave blank if the username is the admission number.",
    )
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

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and hasattr(self.instance, "student_profile"):
            self.fields.pop("admission_number")
        elif self.instance.pk and self.instance.role == Role.STUDENT:
            self.fields["admission_number"].help_text = (
                "Enter the admission number to connect this login after verifying the student. "
                "Leave blank to edit the login only."
            )
        if not actor.is_superuser and actor.role != Role.SUPER_ADMIN:
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=actor.school_id)
            self.fields["school"].required = True
            self.fields["school"].initial = actor.school_id
            self.fields["campus"].queryset = self.fields["campus"].queryset.filter(school_id=actor.school_id)
            self.fields["role"].choices = [(k, v) for k, v in Role.choices if k != Role.SUPER_ADMIN]
        if not self.instance.pk:
            self.fields["password"].required = True
            self.fields["confirm_password"].required = True
            self.fields["password"].help_text = "Required for the new user to sign in."
        else:
            self.fields["password"].help_text = "Leave both password fields blank to keep the current password."

    def _student_record(self, data):
        number = data.get("admission_number") or data.get("username")
        school = data.get("school")
        if not school or not school.is_active or not number:
            raise ValidationError("Choose an active school and enter the student's admission number.")
        records = Student.objects.select_for_update().filter(school=school, admission_number__iexact=number)
        matches = list(records[:2])
        if len(matches) != 1:
            raise ValidationError("Enter a unique admission number for this school. Admit the student first if needed.")
        student = matches[0]
        if student.user_id:
            raise ValidationError("This student already has a login. Use Portal access to review it.")
        if student.portal_link_blocked or student.status != Student.Status.ACTIVE:
            raise ValidationError("Review the student's status and portal access on the student record first.")
        if student.campus.school_id != school.pk or (data.get("campus") and data["campus"] != student.campus):
            raise ValidationError("Select the campus on the student record.")
        for field in ("first_name", "last_name"):
            if not data.get(field) or data[field].casefold() != getattr(student, field).strip().casefold():
                raise ValidationError("Check the first and last names against the student record.")
        conflicts = User.objects.filter(school=school).filter(
            Q(username__iexact=number) | Q(email__iexact=number)
        ).exclude(pk=self.instance.pk)
        if conflicts.exists() or Student.objects.filter(
            school=school, admission_number__iexact=data.get("username", "")
        ).exclude(pk=student.pk).exists():
            raise ValidationError("Another login or student uses this identifier. Review Portal access.")
        return student

    def clean_username(self):
        value = User.normalize_username(self.cleaned_data["username"])
        if User.objects.filter(username__iexact=value).exclude(pk=self.instance.pk).exists():
            raise ValidationError("This username is already in use.")
        return value

    def clean(self):
        cleaned_data = super().clean()
        campus = cleaned_data.get("campus")
        school = cleaned_data.get("school")
        if campus and campus.school != school:
            self.add_error("campus", "Choose a campus in this school.")
        self.student_record = None
        if cleaned_data.get("role") == Role.STUDENT:
            new_student_login = not self.instance.pk or self.instance.role != Role.STUDENT
            if not self.errors and (new_student_login or cleaned_data.get("admission_number")):
                if self.instance.is_staff or self.instance.is_superuser or hasattr(self.instance, "guardian_profile"):
                    raise ValidationError("Use a dedicated student login.")
                try:
                    self.student_record = self._student_record(cleaned_data)
                except ValidationError as error:
                    self.add_error("admission_number" if "admission_number" in self.fields else None, error)
        elif cleaned_data.get("admission_number"):
            self.add_error("admission_number", "Only student logins can be linked to a student record.")
        if self.instance.pk and (hasattr(self.instance, "student_profile") or hasattr(self.instance, "guardian_profile")):
            if {"school", "role", "username", "campus"}.intersection(self.changed_data):
                raise ValidationError("Unlink the portal profile before changing its role, username or placement.")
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
            if user.role in {"student", "parent"}:
                user.set_temporary_password(pwd)
            else:
                user.set_password(pwd)
        elif not user.pk:
            user.set_unusable_password()
        if commit:
            user.save()
            if self.student_record:
                self.student_record.user = user
                self.student_record.save(update_fields=["user", "updated_at"])
        return user
