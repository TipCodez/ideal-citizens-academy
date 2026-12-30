from django.urls import path

from . import access, views

app_name = "accounts"

urlpatterns = [
    path("login/", views.BrandedLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("profile/", views.my_profile, name="profile"),
    path("change-password/", access.change_password, name="change_password"),
    path("portal-access/", access.portal_access, name="portal_access"),
    path("portal-access/<int:pk>/issue/", access.issue_password, name="issue_password"),
    path("users/", views.user_list, name="user_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("users/<int:pk>/toggle-suspend/", views.user_toggle_suspend, name="user_toggle_suspend"),
]
