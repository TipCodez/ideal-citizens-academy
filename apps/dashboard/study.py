from calendar import Calendar
from itertools import groupby

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.academics.models import GradeScale
from apps.assessments.positions import set_positions

from . import learning
from .models import ReadAlert
from .student import account_only, current_class, portal_learner, published_results


def selected_term(request, learner):
    choices = learning.terms(learner)
    value = request.GET.get("term")
    if not value:
        return choices, None
    if not value.isdecimal() or len(value) > 16:
        raise Http404
    return choices, get_object_or_404(choices, pk=int(value))


def attendance_history(request, learner):
    choices, term = selected_term(request, learner)
    marks = learning.attendance(learner)
    if term:
        marks = marks.filter(session__term=term)
    totals = learning.summary(marks)
    months = {}
    for record in marks:
        day = record.session.date
        months.setdefault(day.replace(day=1), {})[day] = record
    history = []
    for month, records in months.items():
        weeks = [[(day.day, records.get(day)) if day.month == month.month else None for day in week]
                 for week in Calendar().monthdatescalendar(month.year, month.month)]
        history.append({"month": month, "weeks": weeks, "records": list(records.values())})
    return {"terms": choices, "selected": term, **totals, "months": history}


def progress(learner, selected=""):
    _, reports = published_results(learner)
    cards = list(reports)
    set_positions(cards)
    subjects = {}
    series = {}
    for card in reversed(cards):
        for result in card.subject_results.all():
            key = str(result.subject_id)
            subjects[key] = result.subject.name
            series.setdefault(key, []).append((card.term, result.average_percentage))
    if selected not in subjects:
        selected = next(iter(subjects), "")
    changes = []
    if cards:
        previous = {r.subject_id: r.average_percentage for r in cards[1].subject_results.all()} if len(cards) > 1 else {}
        for result in cards[0].subject_results.all():
            old = previous.get(result.subject_id)
            delta = result.average_percentage - old if old is not None else None
            changes.append({"result": result, "previous": old, "delta": delta})
        changes.sort(key=lambda row: row["result"].average_percentage, reverse=True)
    scales = GradeScale.objects.filter(school_id=learner.school_id).prefetch_related("boundaries")
    return {"cards": cards, "changes": changes, "scales": scales,
            "subjects": subjects, "selected": selected, "history": series.get(selected, []),
            "subject_name": subjects.get(selected)}


@login_required
@never_cache
@require_GET
def study(request, section):
    learner = portal_learner(request.user)
    if not learner and section != "more":
        return account_only(request)
    if not learner:
        return render(request, "dashboard/more.html", {"access_pending": True})
    enrollment = current_class(learner)
    now = timezone.now()
    data = {"learner": learner, "enrollment": enrollment, "section": section,
            "today": timezone.localdate(), "now": now}
    if section == "attendance":
        data.update(attendance_history(request, learner))
    elif section == "homework":
        jobs = learning.assignments(learner)
        choices, term = selected_term(request, learner)
        if term:
            jobs = jobs.filter(term=term)
        upcoming, past = [], []
        for task in jobs.order_by("due_at", "pk"):
            task.needs_work = learning.needs_work(task, now)
            (upcoming if task.needs_work else past).append(task)
        data.update(terms=choices, selected=term, upcoming=upcoming, past=past[::-1])
    elif section == "timetable":
        lessons = list(learning.lessons_for(enrollment))
        data.update(lessons=lessons, daily=learning.day_plan(lessons))
        for _, group in groupby(lessons, key=lambda item: item.weekday):
            last = None
            for lesson in group:
                if last and last.end_time < lesson.start_time:
                    lesson.gap = last.end_time
                last = lesson
    elif section == "exams":
        exams = learning.programme(learner).filter(kind="exam")
        upcoming = list(exams.filter(ends__gt=now))
        for exam in upcoming:
            exam.days = (timezone.localdate(exam.starts) - timezone.localdate()).days
            exam.seat = exam.seats.get(learner.index_number)
        data.update(exams=upcoming, previous=exams.filter(ends__lte=now).order_by("-starts"))
    elif section == "calendar":
        entries = learning.calendar_entries(learner)
        data.update(upcoming=[e for e in entries if e["day"] >= data["today"]],
                    past=[e for e in reversed(entries) if e["day"] < data["today"]])
    elif section == "progress":
        data.update(progress(learner, request.GET.get("subject", "")))
    return render(request, f"dashboard/{section}.html", data)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def alerts(request):
    learner = portal_learner(request.user)
    if not learner:
        return account_only(request)
    rows = learning.inbox(learner)
    if request.method == "POST":
        key = request.POST.get("key")
        wanted = [row for row in rows if key == "all" or row["key"] == key]
        if not wanted:
            return redirect("dashboard:alerts")
        ReadAlert.objects.bulk_create([
            ReadAlert(student=learner, account=request.user, fingerprint=row["key"])
            for row in wanted if not row["read"]
        ], ignore_conflicts=True)
        if key == "all":
            return redirect("dashboard:alerts")
        row = wanted[0]
        if row["route"] in ("notifications:detail", "dashboard:request_detail", "dashboard:homework_work",
                            "dashboard:resource_detail"):
            return redirect(row["route"], pk=row["anchor"])
        return redirect(reverse(row["route"]) + ("#" + row["anchor"] if row["anchor"] else ""))
    unread = sum(not row["read"] for row in rows)
    if request.GET.get("filter") == "unread":
        rows = [row for row in rows if not row["read"]]
    return render(request, "dashboard/alerts.html", {
        "learner": learner, "unread": unread, "page": Paginator(rows, 25).get_page(request.GET.get("page")),
    })
