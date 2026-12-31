from django import forms
from django.db.models import Q

from .models import Enrollment, Guardian, Student, StudentGuardian

TEXT = "ica-input"


class PortalProfileForm(forms.ModelForm):
    def save(self, commit=True):
        if "user" in self.changed_data:
            # An explicit unlink must survive future logins, enrolments and backfills.
            self.instance.portal_link_blocked = not self.instance.user_id
        return super().save(commit=commit)


class StudentForm(PortalProfileForm):
    recovery_email = forms.EmailField(
        required=False, label="Student email (optional)", widget=forms.EmailInput(attrs={"class": TEXT}),
        help_text="For portal notices and password recovery. Use the student's own email, not a shared family address.",
    )

    def __init__(self, *args, link_account=False, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields.pop("recovery_email")
        if not link_account or not self.instance.pk:
            self.fields.pop("user")
            return
        field = self.fields["user"]
        field.label = "Student portal account"
        field.help_text = "Check the username carefully. This account will see this learner’s classes and results."
        field.queryset = field.queryset.filter(
            Q(student_profile__isnull=True) | Q(student_profile=self.instance),
            Q(campus_id=self.instance.campus_id) | Q(campus__isnull=True),
            school_id=self.instance.school_id, role="student", is_staff=False, is_superuser=False,
        )
        field.label_from_instance = lambda account: f"{account} (@{account.username})"

    class Meta:
        model = Student
        fields = [
            "school", "campus", "admission_number", "first_name", "middle_name", "last_name",
            "date_of_birth", "gender", "photo", "admission_date", "previous_school", "address",
            "medical_notes", "status", "user",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "user": forms.Select(attrs={"class": TEXT}),
            "campus": forms.Select(attrs={"class": TEXT}),
            "admission_number": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. ICA/2026/001"}),
            "first_name": forms.TextInput(attrs={"class": TEXT}),
            "middle_name": forms.TextInput(attrs={"class": TEXT}),
            "last_name": forms.TextInput(attrs={"class": TEXT}),
            "date_of_birth": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "gender": forms.Select(attrs={"class": TEXT}),
            "photo": forms.ClearableFileInput(attrs={"class": TEXT, "accept": "image/*"}),
            "admission_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "previous_school": forms.TextInput(attrs={"class": TEXT}),
            "address": forms.TextInput(attrs={"class": TEXT}),
            "medical_notes": forms.Textarea(attrs={"class": TEXT, "rows": 3}),
            "status": forms.Select(attrs={"class": TEXT}),
        }


class GuardianForm(PortalProfileForm):
    def __init__(self, *args, link_account=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not link_account or not self.instance.pk:
            self.fields.pop("user")
            return
        field = self.fields["user"]
        field.label = "Parent portal account"
        field.help_text = "Verify the username. This account can see the learners linked to this guardian."
        field.queryset = field.queryset.filter(
            Q(guardian_profile__isnull=True) | Q(guardian_profile=self.instance),
            school_id=self.instance.school_id, role="parent", is_staff=False, is_superuser=False,
        )
        field.label_from_instance = lambda account: f"{account} (@{account.username})"

    class Meta:
        model = Guardian
        fields = ["school", "first_name", "last_name", "phone", "alternate_phone", "email", "occupation", "address", "user"]
        widgets = {field: forms.TextInput(attrs={"class": TEXT}) for field in fields}
        widgets["school"] = forms.Select(attrs={"class": TEXT})
        widgets["user"] = forms.Select(attrs={"class": TEXT})
        widgets["email"] = forms.EmailInput(attrs={"class": TEXT})


class NewGuardianForm(forms.ModelForm):
    """The learner supplies the school. Provision access after saving the family."""

    class Meta:
        model = Guardian
        fields = ["first_name", "last_name", "phone", "alternate_phone", "email", "occupation", "address"]
        widgets = GuardianForm.Meta.widgets

    def clean(self):
        data = super().clean()
        if self.instance.school_id and all(data.get(k) for k in ("first_name", "last_name", "phone")):
            if Guardian.objects.filter(
                school_id=self.instance.school_id, first_name__iexact=data["first_name"],
                last_name__iexact=data["last_name"], phone=data["phone"],
            ).exists():
                raise forms.ValidationError(
                    "A guardian with this name and phone number already exists. Verify and select their record above."
                )
        return data


class StudentGuardianForm(forms.ModelForm):
    class Meta:
        model = StudentGuardian
        fields = [
            "guardian", "relationship", "is_primary", "can_pick_up",
            "receives_academic_updates", "receives_financial_updates",
        ]
        widgets = {
            "guardian": forms.Select(attrs={"class": TEXT}),
            "relationship": forms.Select(attrs={"class": TEXT}),
            "is_primary": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "can_pick_up": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "receives_academic_updates": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "receives_financial_updates": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, student=None, guardians, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["guardian"]
        field.required = False
        field.label = "Guardian record"
        field.empty_label = "Create a new guardian"
        field.queryset = guardians
        field.label_from_instance = lambda guardian: f"{guardian} · {guardian.phone} ({guardian.school.code})"
        if student and student.pk:
            field.queryset = guardians.filter(school=student.school).exclude(student_links__student=student)
        if not student or not student.guardian_links.exists():
            self.fields.pop("is_primary")


class EnrollmentForm(forms.ModelForm):
    class Meta:
        model = Enrollment
        fields = ["academic_year", "classroom", "enrolled_on", "roll_number", "status"]
        widgets = {
            "academic_year": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "enrolled_on": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "roll_number": forms.TextInput(attrs={"class": TEXT}),
            "status": forms.Select(attrs={"class": TEXT}),
        }

    def __init__(self, *args, student=None, **kwargs):
        super().__init__(*args, **kwargs)
        if student:
            self.fields["academic_year"].queryset = self.fields["academic_year"].queryset.filter(school=student.school)
            self.fields["classroom"].queryset = self.fields["classroom"].queryset.filter(
                school=student.school, campus=student.campus, is_active=True
            )

