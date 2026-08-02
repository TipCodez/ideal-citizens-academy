from django import forms

from .models import Campus, School

TEXT = "ica-input"


class SchoolForm(forms.ModelForm):
    class Meta:
        model = School
        fields = [
            "name", "code", "motto", "logo", "primary_color", "accent_color",
            "address", "phone", "email", "website", "timezone", "currency",
            "established_year", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Ideal Citizens Academy"}),
            "code": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. ICA"}),
            "motto": forms.TextInput(attrs={"class": TEXT, "placeholder": "Building the Future Today"}),
            "primary_color": forms.TextInput(attrs={"class": TEXT + " ica-color", "type": "color"}),
            "accent_color": forms.TextInput(attrs={"class": TEXT + " ica-color", "type": "color"}),
            "address": forms.TextInput(attrs={"class": TEXT}),
            "phone": forms.TextInput(attrs={"class": TEXT}),
            "email": forms.EmailInput(attrs={"class": TEXT}),
            "website": forms.URLInput(attrs={"class": TEXT}),
            "timezone": forms.TextInput(attrs={"class": TEXT}),
            "currency": forms.TextInput(attrs={"class": TEXT}),
            "established_year": forms.NumberInput(attrs={"class": TEXT}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }


class CampusForm(forms.ModelForm):
    class Meta:
        model = Campus
        fields = ["school", "name", "code", "address", "phone", "is_main", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Main Campus"}),
            "code": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. MAIN"}),
            "address": forms.TextInput(attrs={"class": TEXT}),
            "phone": forms.TextInput(attrs={"class": TEXT}),
            "is_main": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }
