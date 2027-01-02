"""Private homework drafts, immutable submissions and teacher feedback."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.academics.models import HomeworkAssignment, HomeworkAttempt, TeacherAssignment
from apps.accounts.permissions import TEACHING_ROLES, role_required
from apps.audit.utils import log_action
from apps.students.models import Student

from .learning import assignments, needs_work
from .profile import clean_portrait
from .student import account_only, portal_learner


class AnswerForm(forms.Form):
    answer = forms.CharField(required=False, max_length=10000, label="Your answer",
                             widget=forms.Textarea(attrs={"class": "ica-input", "rows": 8}))
    photo = forms.FileField(required=False, label="Photo of your work",
                            help_text="One JPEG, PNG or WebP image, up to 3 MB and 16 megapixels.",
                            widget=forms.FileInput(attrs={"class": "ica-input", "accept": "image/jpeg,image/png,image/webp"}))
    remove_photo = forms.BooleanField(required=False)
    revision = forms.CharField(widget=forms.HiddenInput)

    def clean_photo(self):
        return clean_portrait(self.cleaned_data["photo"], max_side=1800)

    def clean(self):
        data = super().clean()
        if data.get("photo") and data.get("remove_photo"):
            self.add_error("photo", "Choose a new photo or remove the existing one, not both.")
        return data


class ReviewForm(forms.Form):
    feedback = forms.CharField(max_length=2000, label="Feedback for the student",
                               widget=forms.Textarea(attrs={"class": "ica-input", "rows": 5}))
    attempt = forms.IntegerField(widget=forms.HiddenInput)


def open_for_work(task):
    return (task.status == "published" and task.term.status == "active"
            and task.term.academic_year.status == "active" and task.classroom.is_active)


def _student_task(learner, pk, lock=False):
    tasks = assignments(learner).filter(online_submission=True)
    if lock:
        tasks = tasks.select_for_update(of=("self",))
    return get_object_or_404(tasks, pk=pk)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def work(request, pk):
    post = request.method == "POST"
    learner = portal_learner(request.user, lock=post)
    if not learner:
        return account_only(request)
    task = _student_task(learner, pk, lock=post)
    attempts = task.attempts.filter(student=learner)
    latest = attempts.first()
    draft = latest if latest and latest.status == "draft" else None
    revision = latest.updated_at.isoformat() if latest else "new"
    revising = bool(latest and (latest.status == "returned" or latest.number > 1))
    editable = needs_work(task, timezone.now()) and (not latest or latest.status in ("draft", "returned"))
    form = AnswerForm(request.POST if post else None, request.FILES if post else None,
                      initial={"revision": revision, "answer": latest.answer if editable and latest else ""})
    if post:
        action = request.POST.get("action")
        if request.POST.get("revision") != revision:
            messages.warning(request, "Your work changed in another tab. Check the latest version before continuing.")
            return redirect("dashboard:homework_work", pk=pk)
        if not editable or action not in ("save", "submit"):
            return HttpResponseForbidden("This assignment is not accepting this action.")
        if form.is_valid():
            data = form.cleaned_data
            photo = data["photo"] or (draft.photo if draft and not data["remove_photo"] else None)
            if not data["answer"] and not photo:
                form.add_error("answer", "Type an answer or attach a photo of your work.")
            else:
                attempt = draft or HomeworkAttempt(
                    homework=task, student=learner, created_by=request.user,
                    number=latest.number + 1 if latest else 1,
                )
                attempt.answer = data["answer"]
                attempt.photo = photo
                if action == "submit":
                    attempt.status = "submitted"
                    attempt.submitted_at = timezone.now()
                attempt.save()
                if action == "submit":
                    log_action(request.user, "create", attempt, f"Submitted homework attempt {attempt.number}.")
                    messages.success(request, "Homework submitted. Your teacher can now review it.")
                else:
                    messages.success(request, "Draft saved. Submit it when you're ready.")
                return redirect("dashboard:homework_work", pk=pk)
    return render(request, "dashboard/work.html", {
        "learner": learner, "task": task, "form": form, "editable": editable,
        "draft": draft, "revising": revising, "latest": latest,
        "history": attempts.exclude(status="draft").annotate(has_photo=Q(photo__isnull=False)).defer("photo"),
    })


def may_review(user, task):
    if (user.role not in TEACHING_ROLES or task.teacher_id != user.pk or task.school_id != user.school_id
            or not task.online_submission or task.status not in ("published", "closed")
            or not task.school.is_active or task.classroom.school_id != user.school_id
            or task.term.academic_year.school_id != user.school_id or task.subject.school_id != user.school_id
            or user.campus_id not in (None, task.classroom.campus_id)):
        return False
    return task.classroom.class_teacher_id == user.pk or TeacherAssignment.objects.filter(
        school_id=user.school_id, classroom=task.classroom, academic_year=task.term.academic_year,
        subject=task.subject, teacher=user, is_active=True,
    ).exists()


def _teacher_task(user, pk, lock=False):
    tasks = HomeworkAssignment.objects.select_related("classroom", "school", "term__academic_year", "subject")
    if lock:
        tasks = tasks.select_for_update(of=("self",))
    task = get_object_or_404(tasks, pk=pk, teacher=user, school_id=user.school_id)
    if not may_review(user, task):
        raise Http404
    return task


def roster(task):
    return Student.objects.filter(
        school=task.school, campus_id=task.classroom.campus_id, status="active",
        enrollments__classroom=task.classroom, enrollments__academic_year=task.term.academic_year,
        enrollments__status__in=["active", "completed"],
        enrollments__enrolled_on__lte=min(timezone.localdate(), timezone.localdate(task.due_at)),
    )


@role_required(*TEACHING_ROLES)
@never_cache
@require_GET
def submissions(request, pk):
    task = _teacher_task(request.user, pk)
    submitted = task.attempts.filter(student_id=OuterRef("pk"), submitted_at__isnull=False)
    students = roster(task).annotate(
        state=Subquery(submitted.values("status")[:1]),
        sent=Subquery(submitted.values("submitted_at")[:1]),
    ).order_by("last_name", "first_name", "pk")
    selected = request.GET.get("filter")
    options = (("submitted", "Awaiting review"), ("returned", "Revision requested"),
               ("reviewed", "Reviewed"), ("missing", "Not submitted"))
    waiting = students.filter(state="submitted").count()
    if selected == "missing":
        students = students.filter(state__isnull=True)
    elif selected in dict(options):
        students = students.filter(state=selected)
    return render(request, "academics/submissions.html", {
        "task": task, "waiting": waiting, "options": options,
        "page": Paginator(students, 25).get_page(request.GET.get("page")),
    })


@role_required(*TEACHING_ROLES)
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def review(request, pk, student_id):
    post = request.method == "POST"
    task = _teacher_task(request.user, pk, lock=post)
    learner = get_object_or_404(roster(task), pk=student_id)
    history = task.attempts.filter(student=learner, submitted_at__isnull=False).annotate(
        has_photo=Q(photo__isnull=False),
    ).defer("photo")
    latest = history.first()
    if not latest:
        raise Http404
    can_return = open_for_work(task) and learner.enrollments.filter(
        academic_year=task.term.academic_year, classroom=task.classroom, status="active",
    ).exists()
    form = ReviewForm(request.POST if post else None, initial={"attempt": latest.pk})
    if form.is_valid():
        action = request.POST.get("action")
        if latest.status != "submitted" or latest.pk != form.cleaned_data["attempt"]:
            messages.warning(request, "This submission has changed. Review the latest attempt.")
            return redirect("academics:review", pk=pk, student_id=student_id)
        if action not in ("reviewed", "returned") or (action == "returned" and not can_return):
            return HttpResponseForbidden("Only open homework can be returned for revision.")
        latest.feedback = form.cleaned_data["feedback"]
        latest.status = action
        latest.reviewed_by = request.user
        latest.reviewed_at = timezone.now()
        latest.save(update_fields=["status", "feedback", "reviewed_by", "reviewed_at", "updated_at"])
        log_action(request.user, "update", latest, f"Homework: {latest.get_status_display()}.")
        messages.success(request, "Feedback shared with the student.")
        return redirect("academics:submissions", pk=pk)
    return render(request, "academics/review.html", {
        "task": task, "pupil": learner, "latest": latest, "history": history,
        "form": form, "can_return": can_return,
    })


@login_required
@never_cache
@require_GET
def photo(request, pk, attempt_id):
    if request.user.role == "student":
        learner = portal_learner(request.user)
        if not learner:
            raise Http404
        attempts = _student_task(learner, pk).attempts.filter(student=learner)
    else:
        task = _teacher_task(request.user, pk)
        attempts = task.attempts.filter(student__in=roster(task), submitted_at__isnull=False)
    attempt = get_object_or_404(attempts, pk=attempt_id, photo__isnull=False)
    return HttpResponse(bytes(attempt.photo), content_type="image/jpeg")
