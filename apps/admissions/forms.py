from django import forms

from .models import AdmissionApplication, AdmissionInterview, ApplicantDocument

TEXT = "ica-input"


class AdmissionApplicationForm(forms.ModelForm):
    class Meta:
        model = AdmissionApplication
        fields = [
            "school", "campus", "source", "academic_year", "preferred_class",
            "first_name", "middle_name", "last_name", "date_of_birth", "gender",
            "previous_school", "home_address", "medical_notes",
            "guardian_first_name", "guardian_last_name", "guardian_relationship",
            "guardian_phone", "guardian_email", "guardian_address",
            "fee_status", "fee_reference", "internal_notes",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "campus": forms.Select(attrs={"class": TEXT}),
            "source": forms.Select(attrs={"class": TEXT}),
            "academic_year": forms.Select(attrs={"class": TEXT}),
            "preferred_class": forms.Select(attrs={"class": TEXT}),
            "first_name": forms.TextInput(attrs={"class": TEXT}),
            "middle_name": forms.TextInput(attrs={"class": TEXT}),
            "last_name": forms.TextInput(attrs={"class": TEXT}),
            "date_of_birth": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "gender": forms.Select(attrs={"class": TEXT}),
            "previous_school": forms.TextInput(attrs={"class": TEXT}),
            "home_address": forms.TextInput(attrs={"class": TEXT}),
            "medical_notes": forms.Textarea(attrs={"class": TEXT, "rows": 3}),
            "guardian_first_name": forms.TextInput(attrs={"class": TEXT}),
            "guardian_last_name": forms.TextInput(attrs={"class": TEXT}),
            "guardian_relationship": forms.Select(attrs={"class": TEXT}),
            "guardian_phone": forms.TextInput(attrs={"class": TEXT}),
            "guardian_email": forms.EmailInput(attrs={"class": TEXT}),
            "guardian_address": forms.TextInput(attrs={"class": TEXT}),
            "fee_status": forms.Select(attrs={"class": TEXT}),
            "fee_reference": forms.TextInput(attrs={"class": TEXT}),
            "internal_notes": forms.Textarea(attrs={"class": TEXT, "rows": 3}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role == "super_admin"):
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=user.school_id)
            self.fields["campus"].queryset = self.fields["campus"].queryset.filter(school_id=user.school_id)
            self.fields["academic_year"].queryset = self.fields["academic_year"].queryset.filter(school_id=user.school_id)
            self.fields["preferred_class"].queryset = self.fields["preferred_class"].queryset.filter(school_id=user.school_id)
            self.fields["school"].initial = user.school_id
            if user.campus_id:
                self.fields["campus"].initial = user.campus_id


class ApplicantDocumentForm(forms.ModelForm):
    class Meta:
        model = ApplicantDocument
        fields = ["document_type", "file", "status", "verification_notes"]
        widgets = {
            "document_type": forms.Select(attrs={"class": TEXT}),
            "file": forms.ClearableFileInput(attrs={"class": TEXT}),
            "status": forms.Select(attrs={"class": TEXT}),
            "verification_notes": forms.TextInput(attrs={"class": TEXT}),
        }

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        allowed_types = {"application/pdf", "image/jpeg", "image/png"}
        content_type = getattr(uploaded, "content_type", "")
        if content_type not in allowed_types:
            raise forms.ValidationError("Upload a PDF, JPG or PNG document.")
        if uploaded.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The document must be 10 MB or smaller.")
        return uploaded


class AdmissionInterviewForm(forms.ModelForm):
    class Meta:
        model = AdmissionInterview
        fields = ["scheduled_at", "interviewer", "score", "outcome", "notes"]
        widgets = {
            "scheduled_at": forms.DateTimeInput(attrs={"class": TEXT, "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "interviewer": forms.Select(attrs={"class": TEXT}),
            "score": forms.NumberInput(attrs={"class": TEXT, "min": 0, "max": 100}),
            "outcome": forms.Select(attrs={"class": TEXT}),
            "notes": forms.Textarea(attrs={"class": TEXT, "rows": 4}),
        }

    def __init__(self, *args, school=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scheduled_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        if school:
            self.fields["interviewer"].queryset = self.fields["interviewer"].queryset.filter(school=school, is_active=True)


class AdmissionDecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approved", "Approve"), ("waitlisted", "Wait-list"), ("rejected", "Reject")], widget=forms.Select(attrs={"class": TEXT}))
    reason = forms.CharField(widget=forms.Textarea(attrs={"class": TEXT, "rows": 4}))
    conditions = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": TEXT, "rows": 3}))
    expires_on = forms.DateField(required=False, widget=forms.DateInput(attrs={"class": TEXT, "type": "date"}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("decision") == "approved" and not cleaned.get("expires_on"):
            self.add_error("expires_on", "An approved offer requires an expiry date.")
        return cleaned


class OfferAcceptanceForm(forms.Form):
    accepted_by_name = forms.CharField(max_length=160, widget=forms.TextInput(attrs={"class": TEXT}))
    confirm = forms.BooleanField(label="I confirm the guardian accepted the offer and its conditions.")
