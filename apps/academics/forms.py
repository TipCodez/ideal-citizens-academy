from django import forms
from django.db.models import Q

from .models import AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, Subject, TeacherAssignment, Term, TimetableEntry

TEXT = "ica-input"


class AcademicYearForm(forms.ModelForm):
    class Meta:
        model = AcademicYear
        fields = ["school", "name", "start_date", "end_date", "status"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. 2026/2027"}),
            "start_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "status": forms.Select(attrs={"class": TEXT}),
        }


class TermForm(forms.ModelForm):
    class Meta:
        model = Term
        fields = ["academic_year", "name", "sequence", "start_date", "end_date", "status"]
        widgets = {
            "academic_year": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Term 1"}),
            "sequence": forms.NumberInput(attrs={"class": TEXT}),
            "start_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "status": forms.Select(attrs={"class": TEXT}),
        }


class EducationLevelForm(forms.ModelForm):
    class Meta:
        model = EducationLevel
        fields = ["school", "name", "order"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Primary"}),
            "order": forms.NumberInput(attrs={"class": TEXT}),
        }


class ClassRoomForm(forms.ModelForm):
    class Meta:
        model = ClassRoom
        fields = ["school", "campus", "level", "name", "stream", "capacity", "room_number", "class_teacher", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "campus": forms.Select(attrs={"class": TEXT}),
            "level": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Basic 4A"}),
            "stream": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. A"}),
            "capacity": forms.NumberInput(attrs={"class": TEXT}),
            "room_number": forms.TextInput(attrs={"class": TEXT}),
            "class_teacher": forms.Select(attrs={"class": TEXT}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }


class SubjectForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ["school", "name", "code", "levels", "is_core", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Mathematics"}),
            "code": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. MATH"}),
            "levels": forms.SelectMultiple(attrs={"class": TEXT}),
            "is_core": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }


class TeacherAssignmentForm(forms.ModelForm):
    class Meta:
        model = TeacherAssignment
        fields = ["school", "academic_year", "classroom", "subject", "teacher", "is_primary", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "academic_year": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "subject": forms.Select(attrs={"class": TEXT}),
            "teacher": forms.Select(attrs={"class": TEXT}),
            "is_primary": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role == "super_admin"):
            school_id = user.school_id
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=school_id)
            self.fields["academic_year"].queryset = self.fields["academic_year"].queryset.filter(school_id=school_id)
            self.fields["classroom"].queryset = self.fields["classroom"].queryset.filter(school_id=school_id)
            self.fields["subject"].queryset = self.fields["subject"].queryset.filter(school_id=school_id)
            self.fields["teacher"].queryset = self.fields["teacher"].queryset.filter(school_id=school_id, is_active=True)
            self.fields["school"].initial = school_id


class TimetableEntryForm(forms.ModelForm):
    class Meta:
        model = TimetableEntry
        fields = [
            "school", "campus", "term", "classroom", "subject", "teacher",
            "weekday", "start_time", "end_time", "room", "is_active",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "campus": forms.Select(attrs={"class": TEXT}),
            "term": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "subject": forms.Select(attrs={"class": TEXT}),
            "teacher": forms.Select(attrs={"class": TEXT}),
            "weekday": forms.Select(attrs={"class": TEXT}),
            "start_time": forms.TimeInput(attrs={"class": TEXT, "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": TEXT, "type": "time"}),
            "room": forms.TextInput(attrs={"class": TEXT}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role == "super_admin"):
            school_id = user.school_id
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=school_id)
            self.fields["campus"].queryset = self.fields["campus"].queryset.filter(school_id=school_id)
            self.fields["term"].queryset = self.fields["term"].queryset.filter(academic_year__school_id=school_id)
            self.fields["classroom"].queryset = self.fields["classroom"].queryset.filter(school_id=school_id, is_active=True)
            self.fields["subject"].queryset = self.fields["subject"].queryset.filter(school_id=school_id, is_active=True)
            self.fields["teacher"].queryset = self.fields["teacher"].queryset.filter(school_id=school_id, is_active=True)
            self.fields["school"].initial = school_id
            if user.campus_id:
                self.fields["campus"].initial = user.campus_id


class HomeworkAssignmentForm(forms.ModelForm):
    class Meta:
        model = HomeworkAssignment
        fields = [
            "school", "term", "classroom", "subject", "teacher", "title",
            "instructions", "assigned_on", "due_at", "attachment", "online_submission",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "term": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "subject": forms.Select(attrs={"class": TEXT}),
            "teacher": forms.Select(attrs={"class": TEXT}),
            "title": forms.TextInput(attrs={"class": TEXT}),
            "instructions": forms.Textarea(attrs={"class": TEXT, "rows": 7}),
            "assigned_on": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "due_at": forms.DateTimeInput(attrs={"class": TEXT, "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "attachment": forms.ClearableFileInput(attrs={"class": TEXT}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["due_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        if not user:
            return
        if not (user.is_superuser or user.role == "super_admin"):
            school_id = user.school_id
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=school_id)
            self.fields["term"].queryset = self.fields["term"].queryset.filter(academic_year__school_id=school_id)
            classrooms = self.fields["classroom"].queryset.filter(school_id=school_id, is_active=True)
            subjects = self.fields["subject"].queryset.filter(school_id=school_id, is_active=True)
            teachers = self.fields["teacher"].queryset.filter(school_id=school_id, is_active=True)
            if user.role in {"teacher", "class_teacher"}:
                classrooms = classrooms.filter(
                    Q(class_teacher=user) | Q(teacher_assignments__teacher=user, teacher_assignments__is_active=True)
                ).distinct()
                if user.role == "teacher":
                    subjects = subjects.filter(teacher_assignments__teacher=user, teacher_assignments__is_active=True).distinct()
                teachers = teachers.filter(pk=user.pk)
                self.fields["teacher"].initial = user.pk
            self.fields["classroom"].queryset = classrooms
            self.fields["subject"].queryset = subjects
            self.fields["teacher"].queryset = teachers
            self.fields["school"].initial = school_id

    def clean_attachment(self):
        uploaded = self.cleaned_data.get("attachment")
        if not uploaded or not hasattr(uploaded, "content_type"):
            return uploaded
        allowed = {
            "application/pdf", "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "image/jpeg", "image/png",
        }
        if uploaded.content_type not in allowed:
            raise forms.ValidationError("Upload a PDF, Word document, JPG or PNG file.")
        if uploaded.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The attachment must be 10 MB or smaller.")
        return uploaded
