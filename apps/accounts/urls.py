from django.urls import path

from . import access, recovery, views

app_name = "accounts"

urlpatterns = [
    path("login/", views.BrandedLoginView.as_view(), name="login"),
    path("forgot-password/", recovery.password_reset, name="password_reset"),
    path("forgot-password/code/", recovery.password_reset_code, name="password_reset_code"),
    path("reset-password/<uuid:identifier>/", recovery.password_reset_link, name="password_reset_link"),
    path("reset-password/new/", recovery.password_reset_confirm, name="password_reset_confirm"),
    path("reset-password/done/", recovery.password_reset_complete, name="password_reset_complete"),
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
