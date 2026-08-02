from django import forms
from django.db.models import Q

from .models import AttendanceSession

TEXT = "ica-input"


class AttendanceSessionForm(forms.ModelForm):
    class Meta:
        model = AttendanceSession
        fields = ["school", "campus", "term", "classroom", "date"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "campus": forms.Select(attrs={"class": TEXT}),
            "term": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return
        if not (user.is_superuser or user.role == "super_admin"):
            school_id = user.school_id
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=school_id)
            self.fields["campus"].queryset = self.fields["campus"].queryset.filter(school_id=school_id)
            self.fields["term"].queryset = self.fields["term"].queryset.filter(academic_year__school_id=school_id)
            classrooms = self.fields["classroom"].queryset.filter(school_id=school_id, is_active=True)
            if user.role in {"teacher", "class_teacher"}:
                classrooms = classrooms.filter(
                    Q(class_teacher=user) | Q(teacher_assignments__teacher=user, teacher_assignments__is_active=True)
                ).distinct()
            self.fields["classroom"].queryset = classrooms
            self.fields["school"].initial = school_id
            if user.campus_id:
                self.fields["campus"].initial = user.campus_id
