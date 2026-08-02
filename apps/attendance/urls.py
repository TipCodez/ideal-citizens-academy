from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.session_list, name="session_list"),
    path("new/", views.session_create, name="session_create"),
    path("<int:pk>/register/", views.register, name="register"),
    path("<int:pk>/submit/", views.session_submit, name="session_submit"),
    path("<int:pk>/lock/", views.session_lock, name="session_lock"),
    path("absences/", views.absence_report, name="absence_report"),
]
