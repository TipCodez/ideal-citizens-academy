from decimal import Decimal
from functools import partial

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import User
from apps.accounts.provisioning import reconcile_login
from apps.assessments.positions import set_positions
from apps.finance.models import Invoice, Payment
from apps.students.models import EmailChange, StudentPortrait

from .profile import ContactForm, EmailForm, VerifyForm, request_change, send_code, verify_change
from .student import account_only, current_class, linked_students, portal_learner, published_results


@login_required
@never_cache
@require_POST
def check_access(request):
    if request.user.role != "student":
        raise Http404
    if not linked_students(request.user).exists():
        reconcile_login(request.user)
    if linked_students(request.user).exists():
        messages.success(request, "Your student record is connected.")
    else:
        messages.warning(request, "We still can’t verify this login. Ask the school office to check your student account.")
    return redirect("dashboard:personal")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("password", "code")
@transaction.atomic
def profile(request):
    post = request.method == "POST"
    user = request.user
    if post:
        user = User.objects.select_for_update().get(pk=user.pk)
    learner = portal_learner(user, lock=post)
    if not learner:
        return account_only(request)
    change = EmailChange.objects.filter(account=user).first()
    action = request.POST.get("action") if post else None
    contact = ContactForm(request.POST if action == "contact" else None, request.FILES,
                          initial={"address": learner.address, "phone": user.phone})
    email = EmailForm(request.POST if action == "email" else None)
    verify = VerifyForm(request.POST if action == "verify" else None)
    if action == "contact" and contact.is_valid():
        contact.save(user, learner)
        messages.success(request, "Your personal data was updated.")
        return redirect("dashboard:personal")
    if action == "email" and email.is_valid():
        pending = request_change(user, change, email)
        if pending:
            transaction.on_commit(partial(send_code, *pending), robust=True)
            messages.success(request, "Check your new email for a verification code.")
            return redirect("dashboard:personal")
    if action == "verify" and verify.is_valid() and verify_change(user, change, verify):
        messages.success(request, "Email verified. Your sign-in and recovery email has changed.")
        return redirect("dashboard:personal")
    return render(request, "dashboard/personal.html", {
        "learner": learner, "enrollment": current_class(learner), "contact": contact,
        "email": email, "verify": verify, "pending": change if change and change.digest else None,
    })


@login_required
@never_cache
@require_GET
def photo(request):
    learner = get_object_or_404(linked_students(request.user))
    portrait = StudentPortrait.objects.filter(student=learner).first()
    if not portrait:
        raise Http404
    return HttpResponse(bytes(portrait.image), content_type="image/jpeg")


@login_required
@never_cache
@require_GET
def results(request):
    learner = portal_learner(request.user)
    if not learner:
        return account_only(request)
    scores, reports = published_results(learner)
    page = Paginator(scores, 20).get_page(request.GET.get("page"))
    cards = Paginator(reports, 4).get_page(request.GET.get("reports"))
    set_positions(cards)
    return render(request, "dashboard/results.html", {"learner": learner, "scores": page, "reports": cards})


@login_required
@never_cache
@require_GET
def statement(request):
    learner = portal_learner(request.user)
    if not learner:
        return account_only(request)
    return render(request, "dashboard/statement.html", statement_data(request, learner))


def student_invoices(learner):
    return learner.invoices.filter(
        school_id=learner.school_id, term__academic_year__school_id=learner.school_id,
        classroom__school_id=learner.school_id,
    ).exclude(status=Invoice.Status.VOID).select_related("term__academic_year", "classroom").prefetch_related(
        "lines", Prefetch("payments", queryset=Payment.objects.filter(school_id=learner.school_id)),
    )


def statement_data(request, learner):
    from apps.academics.models import Term

    invoices = student_invoices(learner)

    choices = Term.objects.filter(pk__in=invoices.values("term_id")).select_related("academic_year")
    selected = None
    value = request.GET.get("term")
    if value:
        if not value.isdecimal() or len(value) > 16:
            raise Http404
        selected = get_object_or_404(choices, pk=int(value))
        invoices = invoices.filter(term=selected)
    total = sum((invoice.total_amount for invoice in invoices), Decimal("0.00"))
    paid = sum((invoice.amount_paid for invoice in invoices), Decimal("0.00"))
    return {
        "terms": choices, "selected": selected,
        "learner": learner, "invoices": invoices, "currency": learner.school.currency,
        "total": total, "paid": paid, "balance": total - paid,
    }
