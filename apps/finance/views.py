from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import ClassRoom, Term
from apps.audit.utils import log_action

from .forms import (
    ExpenseCategoryForm,
    ExpenseForm,
    ExpensePaymentForm,
    ExpenseReviewForm,
    FeeStructureForm,
    FinanceSummaryForm,
    InvoiceBatchForm,
    PaymentForm,
)
from .models import Expense, ExpenseCategory, FeeStructure, Invoice, Payment
from .services import (
    create_expense,
    generate_invoices,
    mark_expense_paid,
    record_payment,
    review_expense,
    submit_expense,
)


FINANCE_ROLES = {"super_admin", "admin", "accountant"}
EXPENSE_VIEW_ROLES = FINANCE_ROLES | {"auditor"}


def _can_manage(request):
    return request.user.is_superuser or request.user.role in FINANCE_ROLES


def _can_view(request):
    return _can_manage(request) or request.user.role == "parent"


def _invoices_for(request):
    invoices = Invoice.objects.select_related(
        "school", "student", "term", "term__academic_year", "classroom"
    ).prefetch_related("lines", "payments")
    if request.user.is_superuser or request.user.role == "super_admin":
        return invoices
    invoices = invoices.filter(school_id=request.user.school_id)
    if request.user.role == "parent":
        invoices = invoices.filter(
            student__guardian_links__guardian__user=request.user,
            student__guardian_links__receives_financial_updates=True,
        ).exclude(status=Invoice.Status.VOID).distinct()
    return invoices


@login_required
def fee_list(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage fees.")
    fees = FeeStructure.objects.select_related("school", "term", "term__academic_year", "classroom")
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        fees = fees.filter(school_id=request.user.school_id)
    term_id = request.GET.get("term", "").strip()
    if term_id:
        fees = fees.filter(term_id=term_id)
    terms = Term.objects.select_related("academic_year")
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        terms = terms.filter(academic_year__school_id=request.user.school_id)
    return render(request, "finance/fee_list.html", {"fees": fees, "terms": terms, "term_id": term_id})


def _fee_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage fees.")
    fees = FeeStructure.objects.all()
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        fees = fees.filter(school_id=request.user.school_id)
    fee = get_object_or_404(fees, pk=pk) if pk else None
    form = FeeStructureForm(request.POST or None, instance=fee, user=request.user)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if not fee:
            item.created_by = request.user
        item.full_clean()
        item.save()
        log_action(request.user, "update" if fee else "create", item, f"Saved fee structure {item.name}.")
        messages.success(request, "Fee structure was saved.")
        return redirect("finance:fee_list")
    return render(request, "finance/fee_form.html", {"form": form, "fee": fee})


@login_required
def fee_create(request):
    return _fee_form(request)


@login_required
def fee_edit(request, pk):
    return _fee_form(request, pk)


@login_required
def invoice_list(request):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view invoices.")
    invoices = _invoices_for(request)
    term_id = request.GET.get("term", "").strip()
    classroom_id = request.GET.get("classroom", "").strip()
    status = request.GET.get("status", "").strip()
    query = request.GET.get("q", "").strip()
    if term_id:
        invoices = invoices.filter(term_id=term_id)
    if classroom_id:
        invoices = invoices.filter(classroom_id=classroom_id)
    if status:
        invoices = invoices.filter(status=status)
    if query:
        invoices = invoices.filter(
            Q(invoice_number__icontains=query)
            | Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__admission_number__icontains=query)
        )
    terms = Term.objects.select_related("academic_year")
    classrooms = ClassRoom.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        terms = terms.filter(academic_year__school_id=request.user.school_id)
        classrooms = classrooms.filter(school_id=request.user.school_id)
        if request.user.role == "parent":
            visible = _invoices_for(request)
            terms = terms.filter(pk__in=visible.values("term_id"))
            classrooms = classrooms.filter(pk__in=visible.values("classroom_id"))
    return render(request, "finance/invoice_list.html", {
        "invoices": invoices,
        "terms": terms,
        "classrooms": classrooms,
        "term_id": term_id,
        "classroom_id": classroom_id,
        "status": status,
        "query": query,
        "status_choices": Invoice.Status.choices,
        "can_manage": _can_manage(request),
    })


@login_required
@transaction.atomic
def invoice_generate(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to generate invoices.")
    form = InvoiceBatchForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        term = form.cleaned_data["term"]
        classroom = form.cleaned_data["classroom"]
        try:
            created, skipped = generate_invoices(term=term, classroom=classroom, actor=request.user)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            log_action(request.user, "create", classroom, f"Generated {created} invoices and skipped {skipped} existing for {classroom.name}.")
            messages.success(request, f"Invoices generated: {created} created and {skipped} existing invoices skipped.")
            return redirect(f"{reverse('finance:invoice_list')}?term={term.pk}&classroom={classroom.pk}")
    return render(request, "finance/invoice_generate.html", {"form": form})


@login_required
def invoice_detail(request, pk):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view invoices.")
    invoice = get_object_or_404(_invoices_for(request), pk=pk)
    return render(request, "finance/invoice_detail.html", {
        "invoice": invoice,
        "lines": invoice.lines.select_related("fee_structure"),
        "payments": invoice.payments.select_related("received_by"),
        "can_manage": _can_manage(request),
    })


@login_required
def payment_create(request, invoice_pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to record payments.")
    invoice = get_object_or_404(_invoices_for(request), pk=invoice_pk)
    if invoice.status in {Invoice.Status.PAID, Invoice.Status.VOID}:
        messages.warning(request, "This invoice cannot accept another payment.")
        return redirect("finance:invoice_detail", pk=invoice.pk)
    form = PaymentForm(request.POST or None, invoice=invoice, initial={"paid_on": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        try:
            payment = record_payment(invoice=invoice, actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            if hasattr(exc, "message_dict"):
                for field, errors in exc.message_dict.items():
                    form.add_error(field if field in form.fields else None, errors[0])
            else:
                form.add_error(None, exc.messages[0])
        else:
            log_action(request.user, "create", payment, f"Recorded payment {payment.receipt_number} for {invoice.invoice_number}.")
            messages.success(request, f"Payment recorded. Receipt {payment.receipt_number} is ready.")
            return redirect("finance:receipt_detail", pk=payment.pk)
    return render(request, "finance/payment_form.html", {"form": form, "invoice": invoice})


@login_required
def receipt_detail(request, pk):
    if not _can_view(request):
        return HttpResponseForbidden("You do not have permission to view receipts.")
    payment = get_object_or_404(
        Payment.objects.select_related("school", "invoice", "invoice__student", "invoice__term", "received_by").filter(
            invoice__in=_invoices_for(request)
        ),
        pk=pk,
    )
    return render(request, "finance/receipt_detail.html", {"payment": payment, "invoice": payment.invoice})


@login_required
def invoice_void(request, pk):
    if request.method != "POST" or not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to void invoices.")
    invoice = get_object_or_404(_invoices_for(request), pk=pk)
    if invoice.payments.exists():
        messages.error(request, "An invoice with recorded payments cannot be voided.")
    elif invoice.status == Invoice.Status.VOID:
        messages.warning(request, "This invoice is already void.")
    else:
        invoice.status = Invoice.Status.VOID
        invoice.save(update_fields=["status", "updated_at"])
        log_action(request.user, "update", invoice, f"Voided invoice {invoice.invoice_number}.")
        messages.success(request, "Invoice was voided.")
    return redirect("finance:invoice_detail", pk=invoice.pk)


def _can_view_expenses(request):
    return request.user.is_superuser or request.user.role in EXPENSE_VIEW_ROLES


def _can_review_expenses(request):
    return request.user.is_superuser or request.user.role in {"super_admin", "admin"}


def _expenses_for(request):
    expenses = Expense.objects.select_related(
        "school", "category", "created_by", "submitted_by", "reviewed_by", "paid_by"
    )
    if request.user.is_superuser or request.user.role == "super_admin":
        return expenses
    return expenses.filter(school_id=request.user.school_id)


@login_required
def expense_category_list(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage expense categories.")
    categories = ExpenseCategory.objects.select_related("school")
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        categories = categories.filter(school_id=request.user.school_id)
    return render(request, "finance/expense_category_list.html", {"categories": categories})


def _expense_category_form(request, pk=None):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to manage expense categories.")
    categories = ExpenseCategory.objects.all()
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        categories = categories.filter(school_id=request.user.school_id)
    category = get_object_or_404(categories, pk=pk) if pk else None
    form = ExpenseCategoryForm(request.POST or None, instance=category, user=request.user)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if not category:
            item.created_by = request.user
        item.full_clean()
        item.save()
        log_action(request.user, "update" if category else "create", item, f"Saved expense category {item.name}.")
        messages.success(request, "Expense category was saved.")
        return redirect("finance:expense_category_list")
    return render(request, "finance/expense_category_form.html", {"form": form, "category": category})


@login_required
def expense_category_create(request):
    return _expense_category_form(request)


@login_required
def expense_category_edit(request, pk):
    return _expense_category_form(request, pk)


@login_required
def expense_list(request):
    if not _can_view_expenses(request):
        return HttpResponseForbidden("You do not have permission to view expenses.")
    expenses = _expenses_for(request)
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    category_id = request.GET.get("category", "").strip()
    if query:
        expenses = expenses.filter(
            Q(expense_number__icontains=query)
            | Q(vendor__icontains=query)
            | Q(description__icontains=query)
            | Q(payment_reference__icontains=query)
        )
    if status:
        expenses = expenses.filter(status=status)
    if category_id:
        expenses = expenses.filter(category_id=category_id)
    categories = ExpenseCategory.objects.filter(is_active=True)
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        categories = categories.filter(school_id=request.user.school_id)
    total = expenses.aggregate(value=Sum("amount"))["value"] or 0
    show_total = not (request.user.is_superuser or request.user.role == "super_admin")
    return render(request, "finance/expense_list.html", {
        "expenses": expenses,
        "categories": categories,
        "query": query,
        "status": status,
        "category_id": category_id,
        "status_choices": Expense.Status.choices,
        "total": total,
        "show_total": show_total,
        "can_manage": _can_manage(request),
    })


@login_required
def expense_create(request):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to create expenses.")
    form = ExpenseForm(request.POST or None, user=request.user, initial={"expense_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        try:
            expense = create_expense(actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            log_action(request.user, "create", expense, f"Created draft expense {expense.expense_number}.")
            messages.success(request, "Draft expense was created.")
            return redirect("finance:expense_detail", pk=expense.pk)
    return render(request, "finance/expense_form.html", {"form": form, "expense": None})


@login_required
def expense_edit(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to edit expenses.")
    expense = get_object_or_404(_expenses_for(request), pk=pk)
    if not expense.is_editable:
        messages.warning(request, "Only draft or rejected expenses can be edited.")
        return redirect("finance:expense_detail", pk=expense.pk)
    form = ExpenseForm(request.POST or None, instance=expense, user=request.user)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.full_clean()
        item.save()
        log_action(request.user, "update", item, f"Updated expense {item.expense_number}.")
        messages.success(request, "Expense was updated.")
        return redirect("finance:expense_detail", pk=item.pk)
    return render(request, "finance/expense_form.html", {"form": form, "expense": expense})


@login_required
def expense_detail(request, pk):
    if not _can_view_expenses(request):
        return HttpResponseForbidden("You do not have permission to view expenses.")
    expense = get_object_or_404(_expenses_for(request), pk=pk)
    return render(request, "finance/expense_detail.html", {
        "expense": expense,
        "review_form": ExpenseReviewForm(),
        "can_manage": _can_manage(request),
        "can_review": _can_review_expenses(request),
    })


@login_required
def expense_submit(request, pk):
    if request.method != "POST" or not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to submit expenses.")
    expense = get_object_or_404(_expenses_for(request), pk=pk)
    try:
        item = submit_expense(expense=expense, actor=request.user)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        log_action(request.user, "update", item, f"Submitted expense {item.expense_number} for approval.")
        messages.success(request, "Expense was submitted for administrator approval.")
    return redirect("finance:expense_detail", pk=expense.pk)


@login_required
def expense_review(request, pk):
    if request.method != "POST" or not _can_review_expenses(request):
        return HttpResponseForbidden("You do not have permission to review expenses.")
    expense = get_object_or_404(_expenses_for(request), pk=pk)
    form = ExpenseReviewForm(request.POST)
    if form.is_valid():
        approved = form.cleaned_data["decision"] == "approve"
        try:
            item = review_expense(
                expense=expense,
                approved=approved,
                note=form.cleaned_data["review_note"],
                actor=request.user,
            )
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            action = "approved" if approved else "rejected"
            log_action(request.user, "update", item, f"{action.title()} expense {item.expense_number}.")
            messages.success(request, f"Expense was {action}.")
    else:
        messages.error(request, form.errors.get("review_note", ["Choose a valid review decision."])[0])
    return redirect("finance:expense_detail", pk=expense.pk)


@login_required
def expense_mark_paid(request, pk):
    if not _can_manage(request):
        return HttpResponseForbidden("You do not have permission to pay expenses.")
    expense = get_object_or_404(_expenses_for(request), pk=pk)
    if expense.status != Expense.Status.APPROVED:
        messages.warning(request, "Only approved expenses can be marked paid.")
        return redirect("finance:expense_detail", pk=expense.pk)
    form = ExpensePaymentForm(request.POST or None, initial={"paid_on": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        try:
            item = mark_expense_paid(expense=expense, actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            if hasattr(exc, "message_dict"):
                for field, errors in exc.message_dict.items():
                    form.add_error(field if field in form.fields else None, errors[0])
            else:
                form.add_error(None, exc.messages[0])
        else:
            log_action(request.user, "update", item, f"Marked expense {item.expense_number} paid.")
            messages.success(request, "Expense was marked paid.")
            return redirect("finance:expense_detail", pk=item.pk)
    return render(request, "finance/expense_payment_form.html", {"form": form, "expense": expense})


@login_required
def finance_summary(request):
    if not _can_view_expenses(request):
        return HttpResponseForbidden("You do not have permission to view the finance summary.")
    today = timezone.localdate()
    start = today.replace(day=1)
    data = request.GET if request.GET else {
        "school": request.user.school_id or "",
        "start_date": start.isoformat(),
        "end_date": today.isoformat(),
    }
    form = FinanceSummaryForm(data, user=request.user)
    context = {"form": form, "has_summary": False}
    if form.is_valid():
        school = form.cleaned_data["school"]
        start_date = form.cleaned_data["start_date"]
        end_date = form.cleaned_data["end_date"]
        payments = Payment.objects.filter(school=school, paid_on__range=(start_date, end_date))
        paid_expenses = Expense.objects.filter(
            school=school, status=Expense.Status.PAID, paid_on__range=(start_date, end_date)
        )
        collected = payments.aggregate(value=Sum("amount"))["value"] or 0
        spent = paid_expenses.aggregate(value=Sum("amount"))["value"] or 0
        context.update({
            "has_summary": True,
            "school": school,
            "start_date": start_date,
            "end_date": end_date,
            "collected": collected,
            "spent": spent,
            "net": collected - spent,
            "payment_count": payments.count(),
            "expense_count": paid_expenses.count(),
            "pending_approval": Expense.objects.filter(school=school, status=Expense.Status.SUBMITTED).count(),
            "expense_categories": paid_expenses.values("category__name").annotate(total=Sum("amount")).order_by("-total"),
            "recent_payments": payments.select_related("invoice", "invoice__student").order_by("-paid_on", "-id")[:8],
            "recent_expenses": paid_expenses.select_related("category").order_by("-paid_on", "-id")[:8],
        })
    return render(request, "finance/finance_summary.html", context)
