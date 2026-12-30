from django.urls import path

from . import views

app_name = "departments"
urlpatterns = [
    path("<slug:key>/", views.register, name="register"),
    path("<slug:key>/new/", views.edit, name="create"),
    path("<slug:key>/<int:pk>/edit/", views.edit, name="edit"),
    path("<slug:key>/<int:pk>/follow-up/", views.edit, {"follow_up": True}, name="follow_up"),
    path("<slug:key>/<int:pk>/action/", views.transition, name="transition"),
]
