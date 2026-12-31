from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.board, name="board"),
    path("new/", views.compose, name="compose"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/edit/", views.compose, name="edit"),
    path("<int:pk>/publish/", views.publish, name="publish"),
]
