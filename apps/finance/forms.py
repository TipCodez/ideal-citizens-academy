from django import forms
from django.db.models import Q

from apps.academics.models import ClassRoom, Term
from apps.organisations.models import School

from .models import Expense, ExpenseCategory, FeeStructure, Payment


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
        if self.instance.pk:
            self.fields["school"].disabled = True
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


class ExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ["school", "name", "description", "is_active"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "name": forms.TextInput(attrs={"class": TEXT, "placeholder": "e.g. Utilities"}),
            "description": forms.TextInput(attrs={"class": TEXT, "placeholder": "Optional internal description"}),
            "is_active": forms.CheckboxInput(attrs={"class": "ica-checkbox"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not (user.is_superuser or user.role == "super_admin"):
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=user.school_id)
            self.fields["school"].initial = user.school_id


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["school", "category", "vendor", "description", "amount", "expense_date"]
        widgets = {
            "school": forms.Select(attrs={"class": TEXT}),
            "category": forms.Select(attrs={"class": TEXT}),
            "vendor": forms.TextInput(attrs={"class": TEXT, "placeholder": "Supplier or payee"}),
            "description": forms.Textarea(attrs={"class": TEXT, "rows": 3, "placeholder": "What was purchased or paid for?"}),
            "amount": forms.NumberInput(attrs={"class": TEXT, "min": "0.01", "step": "0.01", "inputmode": "decimal"}),
            "expense_date": forms.DateInput(attrs={"class": TEXT, "type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return
        categories = ExpenseCategory.objects.filter(is_active=True)
        if self.instance.pk:
            self.fields["school"].disabled = True
            categories = ExpenseCategory.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.category_id), school_id=self.instance.school_id
            )
        if user.is_superuser or user.role == "super_admin":
            self.fields["category"].queryset = categories
        else:
            self.fields["school"].queryset = self.fields["school"].queryset.filter(pk=user.school_id)
            self.fields["school"].initial = user.school_id
            self.fields["category"].queryset = categories.filter(school_id=user.school_id)

    def clean(self):
        cleaned = super().clean()
        school = cleaned.get("school")
        category = cleaned.get("category")
        if school and category and category.school_id != school.pk:
            raise forms.ValidationError("The selected category must belong to the selected school.")
        return cleaned


class ExpenseReviewForm(forms.Form):
    decision = forms.ChoiceField(
        choices=[("approve", "Approve expense"), ("reject", "Reject expense")],
        widget=forms.RadioSelect,
    )
    review_note = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.Textarea(attrs={"class": TEXT, "rows": 3, "placeholder": "Required when rejecting"}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("decision") == "reject" and not cleaned.get("review_note", "").strip():
            self.add_error("review_note", "Add a reason for rejection.")
        return cleaned


class ExpensePaymentForm(forms.Form):
    paid_on = forms.DateField(widget=forms.DateInput(attrs={"class": TEXT, "type": "date"}))
    payment_method = forms.ChoiceField(choices=Payment.Method.choices, widget=forms.Select(attrs={"class": TEXT}))
    payment_reference = forms.CharField(
        required=False,
        max_length=80,
        widget=forms.TextInput(attrs={"class": TEXT, "placeholder": "Transaction, cheque, or bank reference"}),
    )
    payment_note = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.Textarea(attrs={"class": TEXT, "rows": 3, "placeholder": "Optional payment note"}),
    )


class FinanceSummaryForm(forms.Form):
    school = forms.ModelChoiceField(queryset=School.objects.none(), widget=forms.Select(attrs={"class": TEXT}))
    start_date = forms.DateField(widget=forms.DateInput(attrs={"class": TEXT, "type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"class": TEXT, "type": "date"}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not user:
            return
        if user.is_superuser or user.role == "super_admin":
            self.fields["school"].queryset = School.objects.filter(is_active=True)
        else:
            self.fields["school"].queryset = School.objects.filter(pk=user.school_id)
            self.fields["school"].initial = user.school_id
            self.fields["school"].widget = forms.HiddenInput()

    def clean(self):
        cleaned = super().clean()
        start_date = cleaned.get("start_date")
        end_date = cleaned.get("end_date")
        if start_date and end_date and start_date > end_date:
            raise forms.ValidationError("Start date cannot be after end date.")
        return cleaned
