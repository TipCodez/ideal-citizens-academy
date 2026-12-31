from django.urls import path

from . import documents, portal, schedule, study, views
from .departments import update_task

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("my/profile/", portal.profile, name="personal"),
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
