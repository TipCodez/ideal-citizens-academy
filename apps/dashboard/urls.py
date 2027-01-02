from django.urls import path

from . import cards, documents, homework, portal, resources, schedule, security, services, study, support, views
from .departments import update_task

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("my/profile/", portal.profile, name="personal"),
    path("learning/", resources.library, name="resources"),
    path("learning/new/", resources.edit, name="resource_new"),
    path("learning/<int:pk>/", resources.detail, name="resource_detail"),
    path("learning/<int:pk>/edit/", resources.edit, name="resource_edit"),
    path("learning/<int:pk>/release/", resources.release, name="resource_release"),
    path("learning/<int:pk>/download/", resources.detail, {"download": True}, name="resource_download"),
    path("my/planner/", services.planner, name="planner"),
    path("my/planner/<int:pk>/", services.planner, name="plan_edit"),
    path("my/clearance/", services.clearance, name="clearance"),
    path("clearance/<int:pk>/", services.clearance, name="review_clearance"),
    path("my/transcript.pdf", documents.download, {"kind": "transcript"}, name="transcript_pdf"),
    path("my/homework/<int:pk>/", homework.work, name="homework_work"),
    path("homework/<int:pk>/photo/<int:attempt_id>/", homework.photo, name="homework_photo"),
    path("my/check-access/", portal.check_access, name="check_access"),
    path("my/card/", cards.identity, name="card"),
    path("my/card.pdf", cards.identity, {"download": True}, name="card_pdf"),
    path("cards/<int:pk>/issue/", cards.issue, name="issue_card"),
    path("verify/card/<uuid:token>/", cards.verify, name="verify_card"),
    path("requests/", support.requests, name="requests"),
    path("requests/<int:pk>/", support.detail, name="request_detail"),
    path("my/security/", security.settings_page, name="security"),
    path("my/photo/", portal.photo, name="photo"),
    path("my/results/", portal.results, name="results"),
    path("my/fees/", portal.statement, name="statement"),
    path("my/notifications/", study.alerts, name="alerts"),
    path("my/report/<int:pk>.pdf", documents.download, {"kind": "report"}, name="report_pdf"),
    path("my/receipt/<int:pk>.pdf", documents.download, {"kind": "receipt"}, name="receipt_pdf"),
    path("my/statement.pdf", documents.download, {"kind": "statement"}, name="statement_pdf"),
    path("my/timetable.pdf", documents.download, {"kind": "timetable"}, name="timetable_pdf"),
    path("my/exams.pdf", documents.download, {"kind": "exams"}, name="exams_pdf"),
    path("schedules/", schedule.manage, name="schedule"),
    path("schedules/<int:pk>/edit/", schedule.manage, name="schedule_edit"),
    path("schedules/<int:pk>/release/", schedule.release, name="release"),
    *[path(f"my/{section}/", study.study, {"section": section}, name=section)
      for section in ("academics", "attendance", "homework", "timetable", "calendar", "exams", "progress", "more")],
    path("tasks/<int:pk>/", update_task, name="update_task"),
]
