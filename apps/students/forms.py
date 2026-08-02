from django import forms

from .models import Enrollment, Guardian, Student, StudentGuardian

TEXT = "ica-input"


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = [
            "school", "campus", "admission_number", "first_name", "middle_name", "last_name",
            "date_of_birth", "gender", "photo", "admission_date", "previous_school", "address",
            "medical_notes", "status",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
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


class GuardianForm(forms.ModelForm):
    class Meta:
        model = Guardian
        fields = ["school", "first_name", "last_name", "phone", "alternate_phone", "email", "occupation", "address"]
        widgets = {field: forms.TextInput(attrs={"class": TEXT}) for field in fields}
        widgets["school"] = forms.Select(attrs={"class": TEXT})
        widgets["email"] = forms.EmailInput(attrs={"class": TEXT})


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

    def __init__(self, *args, student=None, **kwargs):
        super().__init__(*args, **kwargs)
        if student:
            self.fields["guardian"].queryset = Guardian.objects.filter(school=student.school)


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

