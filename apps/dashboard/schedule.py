from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.academics.models import ClassRoom, Subject, Term
from apps.accounts.permissions import ACADEMIC_MANAGEMENT_ROLES, has_role, role_required
from apps.audit.utils import log_action
from apps.organisations.models import School

from .models import ScheduleItem


def schools_for(user):
    schools = School.objects.filter(is_active=True)
    return schools if has_role(user, "super_admin") else schools.filter(pk=user.school_id)


class ScheduleForm(forms.ModelForm):
    seating = forms.CharField(
        required=False, max_length=16000, label="Exam seats (optional)",
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "ICA000126, A01"}),
        help_text="One index number and seat per line, separated by a comma. Students see only their own seat.",
    )

    def clean(self):
        data = super().clean()
        seats = {}
        used = set()
        for line in data.get("seating", "").splitlines():
            if not line.strip():
                continue
            index, _, seat = line.partition(",")
            index, seat = index.strip().upper(), seat.strip()
            if (not index or not seat or "," in seat or len(seat) > 30 or
                    index in seats or seat.casefold() in used):
                raise forms.ValidationError("Enter unique index, seat pairs. Seat labels can have up to 30 characters.")
            seats[index] = seat
            used.add(seat.casefold())
        if seats and data.get("kind") != "exam":
            raise forms.ValidationError("Seats can only be assigned for exams.")
        self.instance.seats = seats
        return data

    class Meta:
        model = ScheduleItem
        fields = ("school", "term", "kind", "title", "classroom", "subject", "starts", "ends",
                  "venue", "instructions")
        widgets = {
            "starts": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "ends": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "instructions": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "classroom": "Leave blank for a school-wide date. Required for exams.",
            "subject": "Exams only. Also enter the exam venue below.",
            "starts": "Use Ghana local time.",
            "instructions": "Visible to all recipients. Use the separate seat list for individual seats.",
        }

    def __init__(self, *args, schools, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["seating"] = "\n".join(f"{index}, {seat}" for index, seat in self.instance.seats.items())
        self.fields["school"].queryset = schools
        self.fields["term"].queryset = Term.objects.filter(academic_year__school__in=schools).select_related("academic_year")
        self.fields["classroom"].queryset = ClassRoom.objects.filter(school__in=schools, is_active=True)
        self.fields["subject"].queryset = Subject.objects.filter(school__in=schools)
        if schools.count() == 1:
            self.fields["school"].initial = schools.first()
        for field in self.fields.values():
            field.widget.attrs["class"] = "ica-input"


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
@transaction.atomic
def manage(request, pk=None):
    schools = schools_for(request.user)
    items = ScheduleItem.objects.filter(school__in=schools)
    draft = None
    if pk:
        draft = get_object_or_404(items.select_for_update(), pk=pk, published_at=None)
    form = ScheduleForm(request.POST if request.method == "POST" else None, schools=schools, instance=draft)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if not draft:
            item.created_by = request.user
        item.save()
        log_action(request.user, "update" if draft else "create", item, "Saved schedule draft.")
        messages.success(request, "Draft saved. Review it before publishing.")
        return redirect("dashboard:schedule")
    page = Paginator(items.select_related("school", "term__academic_year", "classroom", "subject")
                     .order_by("-updated_at", "-pk"), 15).get_page(request.GET.get("page"))
    return render(request, "dashboard/schedule.html", {"form": form, "page": page, "draft": draft})


@role_required(*ACADEMIC_MANAGEMENT_ROLES)
@require_POST
@transaction.atomic
def release(request, pk):
    item = get_object_or_404(ScheduleItem.objects.select_for_update(), pk=pk, school__in=schools_for(request.user))
    action = request.POST.get("action")
    if request.POST.get("revision") != item.updated_at.isoformat():
        messages.warning(request, "The schedule changed. Review it again.")
    elif action == "publish" and not item.published_at:
        School.objects.select_for_update().get(pk=item.school_id)
        try:
            item.full_clean(exclude=["published_at"])
            if item.ends <= timezone.now():
                raise ValidationError("Choose a date that has not passed.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            item.published_at = timezone.now()
            item.save(update_fields=["published_at", "updated_at"])
            log_action(request.user, "approve", item, "Published schedule.")
            messages.success(request, "Published to the student calendar.")
    elif action == "withdraw" and item.published_at:
        item.published_at = None
        item.save(update_fields=["published_at", "updated_at"])
        log_action(request.user, "update", item, "Withdrew published schedule.")
        messages.success(request, "Withdrawn. You can now edit this draft.")
    return redirect("dashboard:schedule")
