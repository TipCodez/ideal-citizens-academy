from django.urls import path

from . import views

app_name = "admissions"

urlpatterns = [
    path("", views.application_list, name="application_list"),
    path("new/", views.application_create, name="application_create"),
    path("<int:pk>/", views.application_detail, name="application_detail"),
    path("<int:pk>/edit/", views.application_edit, name="application_edit"),
    path("<int:pk>/submit/", views.application_submit, name="application_submit"),
    path("<int:pk>/documents/new/", views.document_create, name="document_create"),
    path("<int:pk>/interviews/new/", views.interview_create, name="interview_create"),
    path("<int:pk>/decision/", views.application_decide, name="application_decide"),
    path("<int:pk>/offer/accept/", views.offer_accept, name="offer_accept"),
    path("<int:pk>/convert/", views.application_convert, name="application_convert"),
]
