from django.urls import path

from . import views


app_name = "assessments"

urlpatterns = [
    path("", views.assessment_list, name="assessment_list"),
    path("new/", views.assessment_create, name="assessment_create"),
    path("<int:pk>/", views.assessment_detail, name="assessment_detail"),
    path("<int:pk>/edit/", views.assessment_edit, name="assessment_edit"),
    path("<int:pk>/scores/", views.score_entry, name="score_entry"),
    path("<int:pk>/publish/", views.assessment_publish, name="assessment_publish"),
    path("<int:pk>/reopen/", views.assessment_reopen, name="assessment_reopen"),
    path("reports/", views.report_list, name="report_list"),
    path("reports/prepare/", views.report_prepare, name="report_prepare"),
    path("reports/<int:pk>/", views.report_detail, name="report_detail"),
    path("reports/<int:pk>/comments/", views.report_comments, name="report_comments"),
    path("reports/<int:pk>/publish/", views.report_publish, name="report_publish"),
    path("reports/<int:pk>/reopen/", views.report_reopen, name="report_reopen"),
]
