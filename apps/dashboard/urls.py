from django.urls import path

from . import views
from .departments import update_task

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("tasks/<int:pk>/", update_task, name="update_task"),
]
