from django.urls import path

from . import views

app_name = "organisations"

urlpatterns = [
    path("schools/", views.school_list, name="school_list"),
    path("schools/new/", views.school_create, name="school_create"),
    path("schools/<int:pk>/edit/", views.school_edit, name="school_edit"),
    path("campuses/", views.campus_list, name="campus_list"),
    path("campuses/new/", views.campus_create, name="campus_create"),
    path("campuses/<int:pk>/edit/", views.campus_edit, name="campus_edit"),
]
