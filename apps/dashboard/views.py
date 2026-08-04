from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, HomeworkAssignment, Subject, Term, TimetableEntry
from apps.accounts.models import User
from apps.admissions.models import AdmissionApplication
from apps.audit.models import AuditLog
from apps.attendance.models import AttendanceRecord, AttendanceSession
from apps.assessments.models import Assessment, ReportCard
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Guardian, Student
from apps.finance.models import Expense, Invoice, Payment


def _teacher_dashboard(request, today):
    user = request.user
    classes = ClassRoom.objects.filter(school_id=user.school_id, is_active=True).filter(
        Q(class_teacher=user) | Q(teacher_assignments__teacher=user, teacher_assignments__is_active=True)
    ).distinct()
    enrollments = Enrollment.objects.filter(
        classroom__in=classes, status=Enrollment.Status.ACTIVE, student__status=Student.Status.ACTIVE
    )
    weekday = today.isoweekday()
    lessons = TimetableEntry.objects.filter(
        school_id=user.school_id,
        teacher=user,
        weekday=weekday if weekday <= 5 else 1,
        is_active=True,
    ).select_related("classroom", "subject", "term") if weekday <= 5 else TimetableEntry.objects.none()
    today_sessions = AttendanceSession.objects.filter(
        school_id=user.school_id, classroom__in=classes, date=today
    ).select_related("classroom", "term")
    homework = HomeworkAssignment.objects.filter(
        school_id=user.school_id, teacher=user, status=HomeworkAssignment.Status.PUBLISHED
    ).select_related("classroom", "subject").order_by("due_at")
    assessments = Assessment.objects.filter(school_id=user.school_id, teacher=user)
    active_year = AcademicYear.objects.filter(school_id=user.school_id, status="active").first()
    context = {
        "dashboard_kind": "teacher",
        "stats": {
            "active_year": active_year,
            "my_classes": classes.count(),
            "my_students": enrollments.values("student_id").distinct().count(),
            "today_lessons": lessons.count(),
            "draft_registers": today_sessions.filter(status="draft").count(),
            "published_homework": homework.count(),
            "draft_assessments": assessments.filter(status=Assessment.Status.DRAFT).count(),
        },
        "my_classes": classes.select_related("level", "campus")[:6],
        "today_lessons": lessons.order_by("start_time"),
        "today_sessions": today_sessions,
        "upcoming_homework": homework[:5],
        "recent_logs": AuditLog.objects.filter(actor=user)[:5],
    }
    return render(request, "dashboard/home.html", context)


def _school_scope(user, queryset, field="school_id"):
    if user.is_superuser or user.role == "super_admin" or not user.school_id:
        return queryset
    return queryset.filter(**{field: user.school_id})


def _action(label, url_name, description):
    return {"label": label, "url": reverse(url_name), "description": description}


def _role_dashboard(request, today):
    """Build a deliberately limited workspace for every non-admin staff/portal role."""

    user = request.user
    school_id = user.school_id
    active_year = AcademicYear.objects.filter(school_id=school_id, status="active").first()
    base = {
        "dashboard_kind": "role",
        "active_year": active_year,
        "workspace_title": f"{user.role_label} workspace",
        "workspace_subtitle": "Your role-specific tools and school information.",
        "metrics": [],
        "actions": [_action("My profile", "accounts:profile", "Review your account and assigned role.")],
        "recent_items": [],
        "empty_message": "No role activity is available yet.",
    }

    if user.role == "headteacher":
        applications = AdmissionApplication.objects.filter(school_id=school_id)
        assessments = Assessment.objects.filter(school_id=school_id)
        base.update(
            workspace_title="Leadership overview",
            workspace_subtitle="Monitor academic delivery, admissions, and daily attendance.",
            metrics=[
                {"label": "Active learners", "value": Student.objects.filter(school_id=school_id, status="active").count()},
                {"label": "Pending admissions", "value": applications.filter(status__in=["submitted", "under_review", "waitlisted"]).count()},
                {"label": "Today's absences", "value": AttendanceRecord.objects.filter(session__school_id=school_id, session__date=today, status="absent").count()},
                {"label": "Published results", "value": assessments.filter(status=Assessment.Status.PUBLISHED).count()},
            ],
            actions=[
                _action("Attendance overview", "attendance:session_list", "Review today's class registers."),
                _action("Admissions queue", "admissions:application_list", "Review pending applications and decisions."),
                _action("School timetable", "academics:timetable_list", "Review the current teaching schedule."),
                _action("Assessment results", "assessments:assessment_list", "Monitor draft and published assessment results."),
                _action("Report cards", "assessments:report_list", "Review and publish term report cards."),
                _action("Audit trail", "audit:audit_list", "Review security and change history."),
            ],
            recent_items=AuditLog.objects.filter(Q(actor__school_id=school_id) | Q(actor__isnull=True)).select_related("actor")[:6],
            recent_title="Recent school activity",
        )
    elif user.role == "academic_officer":
        base.update(
            workspace_title="Academic operations",
            workspace_subtitle="Coordinate classes, teaching assignments, timetables, and learning work.",
            metrics=[
                {"label": "Active classes", "value": ClassRoom.objects.filter(school_id=school_id, is_active=True).count()},
                {"label": "Subjects", "value": Subject.objects.filter(school_id=school_id).count()},
                {"label": "Scheduled lessons", "value": TimetableEntry.objects.filter(school_id=school_id, is_active=True).count()},
                {"label": "Published homework", "value": HomeworkAssignment.objects.filter(school_id=school_id, status="published").count()},
                {"label": "Draft assessments", "value": Assessment.objects.filter(school_id=school_id, status="draft").count()},
            ],
            actions=[
                _action("Teacher assignments", "academics:teacher_assignment_list", "Allocate teachers to classes and subjects."),
                _action("Manage timetable", "academics:timetable_list", "Plan and review lesson schedules."),
                _action("Homework", "academics:homework_list", "Review assigned learning work."),
                _action("Assessments", "assessments:assessment_list", "Create assessments and verify result publication."),
                _action("Report cards", "assessments:report_list", "Prepare and review learner term reports."),
                _action("Attendance", "attendance:session_list", "Monitor class attendance registers."),
            ],
        )
    elif user.role == "accountant":
        invoices = Invoice.objects.filter(school_id=school_id).prefetch_related("lines", "payments")
        outstanding = [item for item in invoices if item.status in {Invoice.Status.ISSUED, Invoice.Status.PART_PAID}]
        base.update(
            workspace_title="Finance workspace",
            workspace_subtitle="Manage fees, collections, expense approvals, payments, and traceable finance records.",
            metrics=[
                {"label": "Outstanding invoices", "value": len(outstanding)},
                {"label": "Outstanding balance", "value": f"{user.school.currency if user.school_id else 'GHS'} {sum((item.balance_due for item in outstanding), 0):,.2f}"},
                {"label": "Collected today", "value": f"{user.school.currency if user.school_id else 'GHS'} {(Payment.objects.filter(school_id=school_id, paid_on=today).aggregate(value=Sum('amount'))['value'] or 0):,.2f}"},
                {"label": "Expenses awaiting approval", "value": Expense.objects.filter(school_id=school_id, status=Expense.Status.SUBMITTED).count()},
            ],
            actions=[
                _action("Fee setup", "finance:fee_list", "Configure school-wide and class-specific term charges."),
                _action("Generate invoices", "finance:invoice_generate", "Create learner invoices from configured fees."),
                _action("Invoices & payments", "finance:invoice_list", "Find balances, record payments, and print receipts."),
                _action("Expense workflow", "finance:expense_list", "Draft, submit, and pay authorised school expenses."),
                _action("Cash summary", "finance:finance_summary", "Compare fee collections with paid expenses."),
            ],
        )
    elif user.role == "receptionist":
        applications = AdmissionApplication.objects.filter(school_id=school_id)
        base.update(
            workspace_title="Front desk & admissions",
            workspace_subtitle="Handle enquiries, applications, and learner records without administrative controls.",
            metrics=[
                {"label": "Pending applications", "value": applications.filter(status__in=["submitted", "under_review", "waitlisted"]).count()},
                {"label": "All applications", "value": applications.count()},
                {"label": "Active learners", "value": Student.objects.filter(school_id=school_id, status="active").count()},
                {"label": "Guardians", "value": Guardian.objects.filter(school_id=school_id).count()},
            ],
            actions=[
                _action("Start application", "admissions:application_create", "Capture a new admission enquiry."),
                _action("Applications", "admissions:application_list", "Continue or track submitted applications."),
                _action("Student records", "students:student_list", "Find an existing learner record."),
                _action("Guardian records", "students:guardian_list", "Find guardian contact information."),
            ],
        )
    elif user.role == "auditor":
        logs = AuditLog.objects.filter(Q(actor__school_id=school_id) | Q(actor__isnull=True)).select_related("actor")
        base.update(
            workspace_title="Audit & compliance",
            workspace_subtitle="Review traceability and account activity without operational edit access.",
            metrics=[
                {"label": "Today's events", "value": logs.filter(created_at__date=today).count()},
                {"label": "Create events", "value": logs.filter(action="create").count()},
                {"label": "Update events", "value": logs.filter(action="update").count()},
                {"label": "Login events", "value": logs.filter(action="login").count()},
            ],
            actions=[
                _action("Open audit trail", "audit:audit_list", "Filter and inspect recorded system activity."),
                _action("Expense register", "finance:expense_list", "Read approved and paid expense records."),
                _action("Cash summary", "finance:finance_summary", "Compare collections and spending without edit access."),
            ],
            recent_items=logs[:8],
            recent_title="Latest audit events",
        )
    elif user.role == "parent":
        children = Student.objects.filter(guardian_links__guardian__user=user).distinct()
        classroom_ids = Enrollment.objects.filter(student__in=children, status="active").values_list("classroom_id", flat=True)
        homework = HomeworkAssignment.objects.filter(classroom_id__in=classroom_ids, status="published").select_related("classroom", "subject")
        results = Assessment.objects.filter(
            scores__student__guardian_links__guardian__user=user,
            scores__student__guardian_links__receives_academic_updates=True,
            status=Assessment.Status.PUBLISHED,
        ).distinct()
        reports = ReportCard.objects.filter(
            student__guardian_links__guardian__user=user,
            student__guardian_links__receives_academic_updates=True,
            status=ReportCard.Status.PUBLISHED,
        ).distinct()
        base.update(
            workspace_title="Family portal",
            workspace_subtitle="Follow your children's classes, homework, and school information.",
            metrics=[
                {"label": "My children", "value": children.count()},
                {"label": "Active enrolments", "value": Enrollment.objects.filter(student__in=children, status="active").count()},
                {"label": "Published homework", "value": homework.count()},
                {"label": "Published reports", "value": reports.count()},
            ],
            actions=[
                _action("My children", "students:student_list", "View linked learner records."),
                _action("Class timetable", "academics:timetable_list", "See lessons for your children's classes."),
                _action("Homework", "academics:homework_list", "Review published assignments and due dates."),
                _action("Assessment results", "assessments:assessment_list", "View published results for your linked children."),
                _action("Term report cards", "assessments:report_list", "Open published academic and attendance summaries."),
                _action("School fees", "finance:invoice_list", "View authorised invoices, balances, and receipts."),
                _action("My profile", "accounts:profile", "Review your portal account."),
            ],
            parent_homework=homework.order_by("due_at")[:6],
        )
    else:
        role_copy = {
            "student": ("Student portal", "Your personal learning portal is ready; linked student records will appear when enabled."),
            "accountant": ("Finance workspace", "Finance tools will appear here as the fees and accounting module is enabled."),
            "hr_officer": ("People operations", "Staff and HR tools will appear here as the people module is enabled."),
            "librarian": ("Library workspace", "Cataloguing and circulation tools will appear here as the library module is enabled."),
            "nurse": ("School health workspace", "Authorised health and clinic tools will appear here as the health module is enabled."),
            "transport_officer": ("Transport workspace", "Routes, vehicles, and trip tools will appear here as the transport module is enabled."),
            "storekeeper": ("Stores workspace", "Inventory and issue tools will appear here as the stores module is enabled."),
            "counsellor": ("Counselling workspace", "Confidential wellbeing tools will appear here as the counselling module is enabled."),
        }
        base["workspace_title"], base["workspace_subtitle"] = role_copy.get(
            user.role, (f"{user.role_label} workspace", "Your authorised tools will appear here.")
        )

    return render(request, "dashboard/role_home.html", base)


@login_required
def home(request):
    today = timezone.localdate()
    if request.user.role in {"teacher", "class_teacher"}:
        return _teacher_dashboard(request, today)
    if not (request.user.is_superuser or request.user.role in {"super_admin", "admin"}):
        return _role_dashboard(request, today)

    schools = _school_scope(request.user, School.objects.all(), field="id")
    campuses = _school_scope(request.user, Campus.objects.all())
    users = _school_scope(request.user, User.objects.all())
    years = _school_scope(request.user, AcademicYear.objects.all())
    terms = _school_scope(request.user, Term.objects.all(), field="academic_year__school_id")
    levels = _school_scope(request.user, EducationLevel.objects.all())
    classrooms = _school_scope(request.user, ClassRoom.objects.all())
    subjects = _school_scope(request.user, Subject.objects.all())
    students = _school_scope(request.user, Student.objects.all())
    guardians = _school_scope(request.user, Guardian.objects.all())
    enrollments = _school_scope(request.user, Enrollment.objects.all(), field="student__school_id")
    applications = _school_scope(request.user, AdmissionApplication.objects.all())
    attendance_sessions = _school_scope(request.user, AttendanceSession.objects.all())
    attendance_records = _school_scope(request.user, AttendanceRecord.objects.all(), field="session__school_id")
    lessons = _school_scope(request.user, TimetableEntry.objects.all())
    homework = _school_scope(request.user, HomeworkAssignment.objects.all())
    assessments = _school_scope(request.user, Assessment.objects.all())
    expenses = _school_scope(request.user, Expense.objects.all())

    stats = {
        "schools": schools.count(),
        "campuses": campuses.count(),
        "users": users.count(),
        "active_users": users.filter(is_active=True, is_suspended=False).count(),
        "years": years.count(),
        "active_year": years.filter(status="active").first(),
        "terms": terms.count(),
        "levels": levels.count(),
        "classrooms": classrooms.count(),
        "subjects": subjects.count(),
        "students": students.filter(status="active").count(),
        "guardians": guardians.count(),
        "enrollments": enrollments.filter(status="active").count(),
        "applications": applications.count(),
        "pending_applications": applications.filter(status__in=["submitted", "under_review", "waitlisted"]).count(),
        "today_registers": attendance_sessions.filter(date=today).count(),
        "today_absences": attendance_records.filter(session__date=today, status="absent").count(),
        "scheduled_lessons": lessons.filter(is_active=True).count(),
        "published_homework": homework.filter(status="published").count(),
        "published_assessments": assessments.filter(status=Assessment.Status.PUBLISHED).count(),
        "pending_expenses": expenses.filter(status=Expense.Status.SUBMITTED).count(),
    }
    logs = AuditLog.objects.select_related("actor")
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        logs = logs.filter(Q(actor__school_id=request.user.school_id) | Q(actor__isnull=True))
    context = {"dashboard_kind": "management", "stats": stats, "recent_logs": logs[:6]}
    return render(request, "dashboard/home.html", context)
