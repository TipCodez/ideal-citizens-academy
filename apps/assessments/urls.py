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
]

