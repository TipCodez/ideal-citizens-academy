"""Teachers manage drafts; students only see published resources for their class and year."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.academics.models import TeacherAssignment, Term
from apps.accounts.permissions import TEACHING_ROLES, role_required
from apps.audit.utils import log_action

from . import learning
from .models import LearningResource
from .profile import clean_portrait
from .student import account_only, portal_learner


def teaching(user):
    if user.role not in TEACHING_ROLES or user.is_suspended or not user.is_active:
        raise Http404
    scope = TeacherAssignment.objects.filter(
        teacher=user, school_id=user.school_id, school__is_active=True, is_active=True,
        classroom__school_id=user.school_id, classroom__campus__school_id=user.school_id,
        classroom__is_active=True, classroom__campus__is_active=True,
        subject__school_id=user.school_id, subject__is_active=True,
        academic_year__school_id=user.school_id,
    )
    return scope.filter(classroom__campus_id=user.campus_id) if user.campus_id else scope


def authored(user):
    assigned = teaching(user).filter(
        classroom_id=OuterRef("classroom_id"), subject_id=OuterRef("subject_id"),
        academic_year_id=OuterRef("term__academic_year_id"),
    )
    return LearningResource.objects.filter(
        Exists(assigned), created_by=user, school_id=user.school_id,
    ).defer("attachment")


class TeachingChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.classroom.campus.name} · {obj.classroom} · {obj.subject} · {obj.academic_year.name}"


class ResourceForm(forms.ModelForm):
    assignment = TeachingChoice(queryset=None, label="Class and subject")
    upload = forms.FileField(required=False, label="Attachment",
                             help_text="PDF, JPEG, PNG or WebP up to 3 MB. A new file replaces the previous one.",
                             widget=forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png,.webp"}))
    remove = forms.BooleanField(required=False, label="Remove current attachment")

    class Meta:
        model = LearningResource
        fields = ["assignment", "term", "kind", "title", "body", "solution", "upload", "remove"]
        labels = {"kind": "Material type", "body": "Notes or questions", "solution": "Answers for self-check"}
        widgets = {"body": forms.Textarea(attrs={"rows": 6}), "solution": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        scope = teaching(user).select_related("classroom__campus", "subject", "academic_year")
        self.fields["assignment"].queryset = scope
        self.fields["term"].queryset = Term.objects.filter(
            academic_year__in=scope.values("academic_year")
        ).select_related("academic_year")
        if self.instance.pk:
            self.initial["assignment"] = scope.filter(
                classroom=self.instance.classroom, subject=self.instance.subject,
                academic_year=self.instance.term.academic_year,
            ).values_list("pk", flat=True).first()
        if not self.instance.extension:
            del self.fields["remove"]
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "ica-checkbox" if name == "remove" else "ica-input"

    def clean_upload(self):
        upload = self.cleaned_data.get("upload")
        if not upload:
            return
        if upload.size > 3 * 1024 * 1024:
            raise forms.ValidationError("Choose a file up to 3 MB.")
        if upload.name.lower().endswith(".pdf"):
            data = upload.read()
            if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
                raise forms.ValidationError("Choose a valid PDF.")
            return "pdf", data
        return "jpg", clean_portrait(upload, max_side=1800)

    def clean(self):
        data = super().clean()
        assignment, term = data.get("assignment"), data.get("term")
        if assignment and term and assignment.academic_year_id != term.academic_year_id:
            self.add_error("term", "Choose a term in the assigned academic year.")
        if data.get("remove") and data.get("upload"):
            self.add_error("remove", "Choose either remove or replace.")
        if not (data.get("body") or data.get("upload") or self.instance.extension and not data.get("remove")):
            self.add_error("body", "Enter notes or questions, or attach a file.")
        return data

    def save_draft(self):
        obj = self.save(commit=False)
        scope = self.cleaned_data["assignment"]
        obj.school_id, obj.classroom_id, obj.subject_id = scope.school_id, scope.classroom_id, scope.subject_id
        obj.created_by_id = scope.teacher_id
        if self.cleaned_data.get("remove"):
            obj.extension, obj.attachment = "", None
        elif self.cleaned_data["upload"]:
            obj.extension, obj.attachment = self.cleaned_data["upload"]
        obj.save()
        return obj


def visible(request):
    if request.user.role in TEACHING_ROLES:
        return authored(request.user), None
    learner = portal_learner(request.user)
    return (learning.resources(learner) if learner else None), learner


@login_required
@never_cache
@require_GET
def library(request):
    items, learner = visible(request)
    if items is None:
        return account_only(request)
    subjects = items.order_by("subject__name").values_list("subject_id", "subject__name").distinct()
    query = request.GET.get("q", "").strip()[:100]
    kind, subject = request.GET.get("kind", ""), request.GET.get("subject", "")
    if subject.isdecimal() and len(subject) <= 18:
        items = items.filter(subject_id=int(subject))
    if kind in LearningResource.Kind.values:
        items = items.filter(kind=kind)
    if query:
        items = items.filter(Q(title__icontains=query) | Q(body__icontains=query))
    items = items.select_related("classroom", "subject", "term__academic_year").defer("body", "solution")
    if not learner:
        items = items.order_by("-updated_at", "-pk")
    return render(request, "dashboard/resources.html", {
        "learner": learner, "section": "resources" if learner else "", "subjects": subjects,
        "subject": subject, "kinds": LearningResource.Kind.choices, "kind": kind, "query": query,
        "page": Paginator(items, 12).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_GET
def detail(request, pk, download=False):
    items, learner = visible(request)
    if items is None:
        raise Http404
    if download:
        item = get_object_or_404(items.defer(None), pk=pk)
        ext = item.extension or "txt"
        content = bytes(item.attachment) if item.extension else f"{item.title}\n\n{item.body}\n\n{item.solution}"
        types = {"jpg": "image/jpeg", "pdf": "application/pdf", "txt": "text/plain; charset=utf-8"}
        response = HttpResponse(content, content_type=types[ext])
        response["Content-Disposition"] = f'attachment; filename="material-{pk}.{ext}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response
    item = get_object_or_404(items.select_related("subject", "classroom", "term__academic_year"), pk=pk)
    return render(request, "dashboard/resource.html", {"item": item, "learner": learner})


@role_required(*TEACHING_ROLES)
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, pk=None):
    post = request.method == "POST"
    drafts = authored(request.user).filter(published_at=None)
    if post:
        drafts = drafts.select_for_update(of=("self",))
    item = get_object_or_404(drafts, pk=pk) if pk else LearningResource()
    if post and pk and request.POST.get("revision") != item.updated_at.isoformat():
        messages.warning(request, "The draft changed. Review it before editing again.")
        return redirect("dashboard:resource_detail", pk=pk)
    form = ResourceForm(request.POST if post else None, request.FILES if post else None,
                        instance=item, user=request.user)
    if post and form.is_valid():
        item = form.save_draft()
        log_action(request.user, "update" if pk else "create", item, "Saved material draft.")
        messages.success(request, "Draft saved. Preview it before publishing.")
        return redirect("dashboard:resource_detail", pk=item.pk)
    return render(request, "dashboard/resource_form.html", {"form": form, "item": item})


@role_required(*TEACHING_ROLES)
@never_cache
@require_POST
@transaction.atomic
def release(request, pk):
    item = get_object_or_404(authored(request.user).select_for_update(of=("self",)), pk=pk)
    expected = "withdraw" if item.published_at else "publish"
    if request.POST.get("revision") != item.updated_at.isoformat() or request.POST.get("action") != expected:
        messages.warning(request, "This material changed. Review the current version.")
    else:
        item.published_at = timezone.now() if expected == "publish" else None
        item.save(update_fields=["published_at", "updated_at"])
        log_action(request.user, "update", item, f"Learning material: {expected}.")
        messages.success(request, "Published to the class." if item.published_at else "Withdrawn from the class.")
    return redirect("dashboard:resource_detail", pk=pk)
