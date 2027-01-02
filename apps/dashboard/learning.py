"""Read models shared by the portal, calendar, documents and notification centre."""
from collections import Counter
from datetime import timedelta

from django.db.models import Exists, OuterRef, Q, Subquery
from django.utils import timezone

from apps.academics.models import HomeworkAssignment, HomeworkAttempt, Term, TimetableEntry
from apps.notifications.models import Notice
from apps.students.models import Enrollment

from apps.finance.models import Payment

from .models import LearningResource, ReadAlert, RequestUpdate, ScheduleItem, StudentCard, StudentPreferences, StudyPlan


def resources(student):
    roster = Enrollment.objects.filter(
        student=student, classroom_id=OuterRef("classroom_id"), status__in=["active", "completed"],
        academic_year_id=OuterRef("term__academic_year_id"), enrolled_on__lte=timezone.localdate(),
    )
    return LearningResource.objects.filter(
        Exists(roster), school_id=student.school_id, classroom__campus_id=student.campus_id,
        classroom__school_id=student.school_id, subject__school_id=student.school_id,
        term__academic_year__school_id=student.school_id, published_at__lte=timezone.now(),
    ).defer("attachment")


def plans(student):
    return StudyPlan.objects.filter(student=student, created_by_id=student.user_id)


def terms(student):
    return Term.objects.filter(
        academic_year__school_id=student.school_id,
        academic_year__in=student.enrollments.filter(status__in=["active", "completed"]).values("academic_year"),
    ).select_related("academic_year").order_by("-start_date")


def assignments(student):
    attempts = HomeworkAttempt.objects.filter(student=student, homework_id=OuterRef("pk"))
    roster = Enrollment.objects.filter(
        student=student, classroom_id=OuterRef("classroom_id"),
        academic_year_id=OuterRef("term__academic_year_id"), status__in=["active", "completed"],
        enrolled_on__lte=OuterRef("due_at__date"),
    )
    return HomeworkAssignment.objects.filter(
        Exists(roster), school_id=student.school_id, classroom__campus_id=student.campus_id,
        classroom__school_id=student.school_id,
        term__academic_year__school_id=student.school_id, subject__school_id=student.school_id,
        status__in=["published", "closed"], assigned_on__lte=timezone.localdate(),
    ).annotate(
        work_status=Subquery(attempts.values("status")[:1]),
        work_number=Subquery(attempts.values("number")[:1]),
        enrolled=Exists(roster.filter(status="active", enrolled_on__lte=timezone.localdate())),
    ).select_related("subject", "term__academic_year", "teacher", "classroom")


def needs_work(task, now):
    if task.status != "published" or not task.enrolled or not task.classroom.is_active:
        return False
    if task.term.status != "active" or task.term.academic_year.status != "active":
        return False
    if task.work_status in ("submitted", "reviewed"):
        return False
    return task.due_at >= now or task.work_status == "returned" or (task.work_number or 0) > 1


def lessons_for(enrollment):
    if not enrollment:
        return TimetableEntry.objects.none()
    return TimetableEntry.objects.filter(
        school_id=enrollment.student.school_id, campus_id=enrollment.student.campus_id,
        classroom_id=enrollment.classroom_id, term__academic_year=enrollment.academic_year,
        term__status="active", is_active=True,
    ).select_related("subject", "teacher", "term")


def day_plan(lessons):
    now = timezone.localtime()
    today = [lesson for lesson in lessons if lesson.weekday == now.isoweekday()
             and lesson.term.start_date <= now.date() <= lesson.term.end_date]
    upcoming = False
    for lesson in today:
        if lesson.start_time <= now.time() < lesson.end_time:
            lesson.phase = "Now"
        elif lesson.start_time > now.time() and not upcoming:
            lesson.phase = "Next"
            upcoming = True
        elif lesson.end_time <= now.time():
            lesson.phase = "Finished"
    return today


def attendance(student):
    return student.attendance_records.filter(
        session__school_id=student.school_id, session__campus_id=student.campus_id,
        session__status__in=["submitted", "locked"], session__date__lte=timezone.localdate(),
    ).exclude(status="unmarked").select_related("session__term__academic_year").order_by("-session__date")


def summary(records):
    counts = Counter(record.status for record in records)
    attended = counts["present"] + counts["late"]
    total = attended + counts["absent"]
    return {
        "rate": f"{attended / total:.1%}" if total else "—",
        "counts": [(status.title(), counts[status]) for status in ("present", "late", "absent", "excused")],
    }


def notices(student):
    return Notice.objects.filter(school_id=student.school_id, published_at__isnull=False,
                                 audience__in=["students", "both"]).order_by("-published_at")


def programme(student):
    roster = student.enrollments.filter(
        classroom_id=OuterRef("classroom_id"), academic_year_id=OuterRef("term__academic_year_id"),
        status__in=["active", "completed"],
    )
    return ScheduleItem.objects.filter(
        Q(classroom__isnull=True) | Exists(roster), school_id=student.school_id,
        term__academic_year__school_id=student.school_id, published_at__isnull=False,
    ).select_related("subject", "term__academic_year", "classroom")


def calendar_entries(student):
    items = []

    def append(day, label, title, detail=""):
        items.append({"day": day, "label": label, "title": title, "detail": detail})

    for term in terms(student):
        append(term.start_date, "Opening", str(term))
        append(term.end_date, "Closing", str(term))
    for item in programme(student):
        start, end = timezone.localtime(item.starts), timezone.localtime(item.ends)
        until = end.strftime("%d %b %H:%M" if start.date() != end.date() else "%H:%M")
        append(start.date(), item.get_kind_display(), item.title, f"{start:%H:%M} – {until}  {item.venue}")
    for notice in notices(student).filter(kind="event", event_at__isnull=False):
        when = timezone.localtime(notice.event_at)
        append(when.date(), "Event", notice.title, f"{when:%H:%M}  {notice.venue}")
    for task in assignments(student):
        when = timezone.localtime(task.due_at)
        append(when.date(), "Homework", task.title, f"{task.subject.name} · Due {when:%H:%M}")
    for plan in plans(student).filter(completed_at=None):
        when = timezone.localtime(plan.starts)
        append(when.date(), "Study", plan.title, f"{when:%H:%M}")
    return sorted(items, key=lambda row: row["day"])


def alert_rows(student):
    """Project only currently visible records; withdrawals immediately remove alerts."""
    from .student import current_class, published_results

    rows = []
    now = timezone.now()
    prefs = getattr(student.user, "student_preferences", None) or StudentPreferences()
    muted = set()
    if not prefs.show_learning:
        muted.update(["task", "due", "lesson", "feedback"])
    if not prefs.show_attendance:
        muted.add("attendance")
    if not prefs.show_payments:
        muted.add("fees")

    def add(kind, obj, when, title, url, anchor=""):
        if kind in muted:
            return
        stamp = when or obj.updated_at
        rows.append({"key": f"{kind}:{obj.pk}:{stamp.isoformat()}", "when": stamp,
                     "title": title, "route": url, "anchor": anchor})

    if prefs.show_learning:
        for item in resources(student).only("title", "published_at", "subject__name").select_related("subject")[:30]:
            add("resource", item, item.published_at, f"{item.subject.name}: {item.title}",
                "dashboard:resource_detail", item.pk)
        for plan in plans(student).filter(completed_at=None, remind_at__lte=now).order_by("-remind_at")[:30]:
            add("study", plan, plan.remind_at, f"Study: {plan.title}", "dashboard:planner", f"plan-{plan.pk}")
    for update in RequestUpdate.objects.filter(
        ticket__student=student, ticket__school_id=student.school_id, ticket__created_by_id=student.user_id,
        staff_reply=True,
    ).select_related("ticket").order_by("-pk")[:30]:
        add("support", update, update.created_at, f"{update.ticket}: {update.get_status_display()}",
            "dashboard:request_detail", update.ticket_id)
    card = StudentCard.objects.filter(student=student).defer("official_photo").first()
    if card:
        add("id", card, card.updated_at, "Student ID status updated", "dashboard:card")
    for notice in notices(student)[:60]:
        add("notice", notice, notice.published_at, notice.title, "notifications:detail", notice.pk)
    visible = assignments(student)
    for review in HomeworkAttempt.objects.filter(
        student=student, homework__in=visible.filter(online_submission=True), reviewed_at__isnull=False,
    ).select_related("homework").defer("photo").order_by("-reviewed_at")[:30]:
        add("feedback", review, review.reviewed_at,
            f"{review.get_status_display()}: {review.homework.title} (attempt {review.number})",
            "dashboard:homework_work", review.homework_id)
    for task in visible.order_by("-updated_at")[:50]:
        add("task", task, task.updated_at, f"Homework: {task.title}", "dashboard:homework", f"task-{task.pk}")
        if needs_work(task, now) and now <= task.due_at <= now + timedelta(days=1):
            add("due", task, task.due_at - timedelta(days=1), f"Due soon: {task.title}",
                "dashboard:homework", f"task-{task.pk}")
    for item in programme(student).order_by("-published_at")[:40]:
        route = "dashboard:exams" if item.kind == "exam" else "dashboard:calendar"
        add("date", item, item.published_at, f"{item.get_kind_display()}: {item.title}", route)
    scores, cards = published_results(student)
    for score in scores.order_by("-assessment__published_at")[:40]:
        add("grade", score, score.assessment.published_at, f"Result: {score.assessment.title}", "dashboard:results")
    for report in cards[:12]:
        add("report", report, report.published_at, f"Report: {report.term}", "dashboard:results", "reports")
    for row in attendance(student)[:30]:
        add("attendance", row, row.updated_at, f"{row.session.date:%d %b}: {row.get_status_display()}",
            "dashboard:attendance")
    for payment in Payment.objects.filter(
        invoice__student=student, school_id=student.school_id, invoice__school_id=student.school_id,
    ).exclude(invoice__status="void")[:30]:
        add("fees", payment, payment.created_at, f"Receipt: {payment.receipt_number}", "dashboard:statement")
    for lesson in lessons_for(current_class(student)).filter(updated_at__gt=now - timedelta(days=30)):
        add("lesson", lesson, lesson.updated_at, f"Timetable: {lesson.subject.name}", "dashboard:timetable")
    return sorted(rows, key=lambda row: row["when"], reverse=True)


def inbox(student):
    rows = alert_rows(student)
    read = set(ReadAlert.objects.filter(
        student=student, account_id=student.user_id, fingerprint__in=[row["key"] for row in rows],
    ).values_list("fingerprint", flat=True))
    for row in rows:
        row["read"] = row["key"] in read
    return rows
