from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import SCHOOL_LEADERSHIP_ROLES, has_role, role_required
from apps.audit.utils import log_action
from apps.organisations.models import School
from apps.students.models import Guardian, Student

from .forms import NoticeForm
from .models import Delivery, Notice
from .recipients import notice_addresses
from .services import notify_notice


def _schools(user):
    schools = School.objects.filter(is_active=True)
    return schools if has_role(user, "super_admin") else schools.filter(pk=user.school_id)


def _visible(user):
    notices = Notice.objects.filter(school__in=_schools(user)).select_related("school")
    if has_role(user, *SCHOOL_LEADERSHIP_ROLES):
        return notices
    if user.role == "student" and Student.objects.filter(
        school_id=user.school_id, user=user, status="active", portal_link_blocked=False,
    ).filter(**({"campus_id": user.campus_id} if user.campus_id else {})).exists():
        audience = Notice.Audience.STUDENTS
    elif user.role == "parent" and Guardian.objects.filter(
        school_id=user.school_id, user=user, portal_link_blocked=False,
        student_links__student__school_id=user.school_id, student_links__student__status="active",
    ).exists():
        audience = Notice.Audience.GUARDIANS
    else:
        return notices.none()
    return notices.filter(published_at__isnull=False, audience__in=[audience, Notice.Audience.BOTH])


@login_required
def board(request):
    notices = _visible(request.user).order_by(F("published_at").desc(nulls_first=True), "-pk")
    return render(request, "notifications/board.html", {
        "page": Paginator(notices, 20).get_page(request.GET.get("page")),
        "manage": has_role(request.user, *SCHOOL_LEADERSHIP_ROLES),
    })


@role_required(*SCHOOL_LEADERSHIP_ROLES)
@transaction.atomic
def compose(request, pk=None):
    draft = None
    if pk:
        draft = get_object_or_404(_visible(request.user).select_for_update(of=("self",)),
                                  pk=pk, published_at=None)
    form = NoticeForm(request.POST if request.method == "POST" else None, instance=draft,
                      schools=_schools(request.user))
    if request.method == "POST" and form.is_valid():
        notice = form.save(commit=False)
        if not draft:
            notice.created_by = request.user
        notice.save()
        log_action(request.user, "update" if draft else "create", notice, "Saved notice draft.")
        return redirect("notifications:detail", pk=notice.pk)
    return render(request, "notifications/form.html", {"form": form})


@login_required
def detail(request, pk):
    notice = get_object_or_404(_visible(request.user), pk=pk)
    context = {"notice": notice}
    if has_role(request.user, *SCHOOL_LEADERSHIP_ROLES):
        if notice.published_at:
            context["counts"] = Delivery.objects.filter(
                kind="notice", school=notice.school, source_id=pk
            ).values("state").annotate(total=Count("pk")).order_by("state")
        else:
            context["recipients"] = len(notice_addresses(notice))
    return render(request, "notifications/detail.html", context)


@role_required(*SCHOOL_LEADERSHIP_ROLES)
@require_POST
@transaction.atomic
def publish(request, pk):
    notice = get_object_or_404(_visible(request.user).select_for_update(of=("self",)), pk=pk)
    if notice.published_at:
        messages.info(request, "Already published. No further emails were queued.")
    elif request.POST.get("revision") != notice.updated_at.isoformat():
        messages.warning(request, "This draft has changed. Review it again before publishing.")
    elif notice.kind == Notice.Kind.EVENT and notice.event_at <= timezone.now():
        messages.error(request, "Edit the event and choose a future time before publishing.")
    else:
        notice.published_at = timezone.now()
        notice.save(update_fields=["published_at", "updated_at"])
        notify_notice(notice)
        log_action(request.user, "approve", notice, f"Published notice for {notice.get_audience_display()}.")
        messages.success(request, "Published on the notice board. Emails queued for eligible addresses.")
    return redirect("notifications:detail", pk=pk)
