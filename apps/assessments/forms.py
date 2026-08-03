from django import forms
from django.db.models import Q

from apps.academics.models import ClassRoom, GradeScale, Subject, TeacherAssignment, Term

from .models import Assessment, ReportCard


TEXT = "ica-input"


class AssessmentForm(forms.ModelForm):
    class Meta:
        model = Assessment
        fields = [
            "school",
            "term",
            "classroom",
            "subject",
            "teacher",
            "grade_scale",
            "title",
            "kind",
            "assessment_date",
            "max_score",
            "instructions",
        ]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "term": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "subject": forms.Select(attrs={"class": TEXT}),
            "teacher": forms.Select(attrs={"class": TEXT}),
            "grade_scale": forms.Select(attrs={"class": TEXT}),
            "title": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Fractions quiz 1"}),
            "kind": forms.Select(attrs={"class": TEXT}),
            "assessment_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "max_score": forms.NumberInput(attrs={"class": TEXT, "min": "0.01", "step": "0.01"}),
            "instructions": forms.Textarea(attrs={"class": TEXT, "rows": 4}),
        }
        help_texts = {
            "grade_scale": "Optional. Select a configured scale to calculate grades and remarks.",
            "max_score": "Scores will be converted to a percentage before grade boundaries are applied.",
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return

        if user.is_superuser or user.role == "super_admin":
            return

        school_id = user.school_id
        self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=school_id)
        self.fields["term"].queryset = Term.objects.filter(academic_year__school_id=school_id)
        self.fields["classroom"].queryset = ClassRoom.objects.filter(school_id=school_id, is_active=True)
        self.fields["subject"].queryset = Subject.objects.filter(school_id=school_id, is_active=True)
        self.fields["teacher"].queryset = self.fields["teacher"].queryset.filter(
            school_id=school_id, role__in=["teacher", "class_teacher", "academic_officer"], is_active=True
        )
        self.fields["grade_scale"].queryset = GradeScale.objects.filter(school_id=school_id)
        self.fields["school"].initial = school_id

        default_scale = GradeScale.objects.filter(school_id=school_id, is_default=True).first()
        if default_scale and not self.instance.pk:
            self.fields["grade_scale"].initial = default_scale

        if user.role in {"teacher", "class_teacher"}:
            assignments = TeacherAssignment.objects.filter(teacher=user, is_active=True)
            self.fields["classroom"].queryset = self.fields["classroom"].queryset.filter(
                Q(class_teacher=user) | Q(teacher_assignments__in=assignments)
            ).distinct()
            self.fields["subject"].queryset = self.fields["subject"].queryset.filter(
                Q(teacher_assignments__in=assignments)
                | Q(levels__classrooms__class_teacher=user)
            ).distinct()
            self.fields["teacher"].queryset = self.fields["teacher"].queryset.filter(pk=user.pk)
            self.fields["teacher"].initial = user.pk


class ReportBatchForm(forms.Form):
    term = forms.ModelChoiceField(queryset=Term.objects.none(), widget=forms.Select(attrs={"class": TEXT}))
    classroom = forms.ModelChoiceField(queryset=ClassRoom.objects.none(), widget=forms.Select(attrs={"class": TEXT}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return
        if user.is_superuser or user.role == "super_admin":
            self.fields["term"].queryset = Term.objects.select_related("academic_year")
            self.fields["classroom"].queryset = ClassRoom.objects.filter(is_active=True)
            return
        self.fields["term"].queryset = Term.objects.filter(academic_year__school_id=user.school_id).select_related("academic_year")
        classrooms = ClassRoom.objects.filter(school_id=user.school_id, is_active=True)
        if user.role in {"teacher", "class_teacher"}:
            classrooms = classrooms.filter(class_teacher=user)
        self.fields["classroom"].queryset = classrooms

    def clean(self):
        cleaned = super().clean()
        term = cleaned.get("term")
        classroom = cleaned.get("classroom")
        if term and classroom and term.academic_year.school_id != classroom.school_id:
            raise forms.ValidationError("The selected term and class must belong to the same school.")
        return cleaned


class ReportCommentForm(forms.ModelForm):
    class Meta:
        model = ReportCard
        fields = ["teacher_comment", "headteacher_comment"]
        widgets = {
            "teacher_comment": forms.Textarea(attrs={"class": TEXT, "rows": 5, "placeholder": "Summarise progress, strengths, and next steps."}),
            "headteacher_comment": forms.Textarea(attrs={"class": TEXT, "rows": 5, "placeholder": "Optional leadership comment."}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role in {"super_admin", "admin", "headteacher", "academic_officer"}):
            self.fields.pop("headteacher_comment")
