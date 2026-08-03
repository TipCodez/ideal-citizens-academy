from django import forms

from apps.academics.models import ClassRoom, Term

from .models import FeeStructure, Payment


TEXT = "ica-input"


class FeeStructureForm(forms.ModelForm):
    class Meta:
        model = FeeStructure
        fields = ["school", "term", "classroom", "name", "category", "amount", "due_date", "description", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "term": forms.Select(attrs={"class": TEXT}),
            "classroom": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Term tuition"}),
            "category": forms.Select(attrs={"class": TEXT}),
            "amount": forms.NumberInput(attrs={"class": TEXT, "min": "0.01", "step": "0.01"}),
            "due_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
            "description": forms.TextInput(attrs={"class": TEXT, "placeholder": "Optional description shown on invoices"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role == "super_admin"):
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=user.school_id)
            self.fields["term"].queryset = Term.objects.filter(academic_year__school_id=user.school_id)
            self.fields["classroom"].queryset = ClassRoom.objects.filter(school_id=user.school_id, is_active=True)
            self.fields["school"].initial = user.school_id


class InvoiceBatchForm(forms.Form):
    term = forms.ModelChoiceField(queryset=Term.objects.none(), widget=forms.Select(attrs={"class": TEXT}))
    classroom = forms.ModelChoiceField(queryset=ClassRoom.objects.none(), widget=forms.Select(attrs={"class": TEXT}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return
        if user.is_superuser or user.role == "super_admin":
            self.fields["term"].queryset = Term.objects.select_related("academic_year")
            self.fields["classroom"].queryset = ClassRoom.objects.filter(is_active=True)
        else:
            self.fields["term"].queryset = Term.objects.filter(academic_year__school_id=user.school_id).select_related("academic_year")
            self.fields["classroom"].queryset = ClassRoom.objects.filter(school_id=user.school_id, is_active=True)

    def clean(self):
        cleaned = super().clean()
        term = cleaned.get("term")
        classroom = cleaned.get("classroom")
        if term and classroom and term.academic_year.school_id != classroom.school_id:
            raise forms.ValidationError("The selected term and class must belong to the same school.")
        return cleaned


class PaymentForm(forms.Form):
    amount = forms.DecimalField(
        min_value=0.01, max_digits=12, decimal_places=2,
        widget=forms.NumberInput(attrs={"class": TEXT, "min": "0.01", "step": "0.01"}),
    )
    method = forms.ChoiceField(choices=Payment.Method.choices, widget=forms.Select(attrs={"class": TEXT}))
    paid_on = forms.DateField(widget=forms.DateInput(attrs={"class": TEXT, "type": "date"}))
    reference = forms.CharField(
        required=False, max_length=80,
        widget=forms.TextInput(attrs={"class": TEXT, "placeholder": "Transaction, cheque, or bank reference"}),
    )
    note = forms.CharField(
        required=False, max_length=255,
        widget=forms.Textarea(attrs={"class": TEXT, "rows": 3, "placeholder": "Optional internal note"}),
    )

    def __init__(self, *args, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.invoice = invoice
        if invoice:
            self.fields["amount"].help_text = f"Outstanding balance: {invoice.school.currency} {invoice.balance_due:,.2f}"
            self.fields["amount"].widget.attrs["max"] = str(invoice.balance_due)

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if self.invoice and amount > self.invoice.balance_due:
            raise forms.ValidationError(f"Payment cannot exceed the outstanding balance of {self.invoice.balance_due}.")
        return amount
