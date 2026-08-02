from django.contrib import messages
from django.db import models
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View
from django.http import HttpResponseForbidden

from apps.audit.utils import log_action

from .forms import BrandedAuthenticationForm, UserForm
from .models import User
from .permissions import ADMIN_ROLES, role_required


class BrandedLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = BrandedAuthenticationForm
    # Keep the sign-in form available when a browser already has a session.
    # This lets staff explicitly switch from an administrator account to a
    # teacher account without first having to discover the sign-out action.
    redirect_authenticated_user = False

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(self.request.user, "login", target=self.request.user, description="User signed in.")
        return response


def logout_view(request):
    if request.user.is_authenticated:
        log_action(request.user, "logout", target=request.user, description="User signed out.")
    auth_logout(request)
    return redirect("accounts:login")


@role_required(*ADMIN_ROLES)
def user_list(request):
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    users = User.objects.select_related("school", "campus").all()
    if q:
        users = users.filter(username__icontains=q) | users.filter(first_name__icontains=q) | users.filter(last_name__icontains=q) | users.filter(email__icontains=q)
    if role:
        users = users.filter(role=role)
    context = {
        "users": users.order_by("first_name", "last_name"),
        "q": q,
        "role": role,
        "roles": User._meta.get_field("role").choices,
        "total": User.objects.count(),
        "active_count": User.objects.filter(is_active=True, is_suspended=False).count(),
        "inactive_count": User.objects.filter(models.Q(is_active=False) | models.Q(is_suspended=True)).count(),
        "password_missing_count": sum(not user.has_usable_password() for user in users),
    }
    return render(request, "accounts/user_list.html", context)


@role_required(*ADMIN_ROLES)
def user_create(request):
    if request.method == "POST":
        form = UserForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            log_action(request.user, "create", target=user, description=f"Created user {user.username}.")
            messages.success(request, f"User “{user.get_full_name() or user.username}” was created.")
            return redirect("accounts:user_list")
    else:
        form = UserForm()
    return render(request, "accounts/user_form.html", {"form": form, "mode": "create"})


@role_required(*ADMIN_ROLES)
def user_edit(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = UserForm(request.POST, request.FILES, instance=user_obj)
        if form.is_valid():
            user_obj = form.save()
            log_action(request.user, "update", target=user_obj, description=f"Updated user {user_obj.username}.")
            messages.success(request, f"User “{user_obj.get_full_name() or user_obj.username}” was updated.")
            return redirect("accounts:user_list")
    else:
        form = UserForm(instance=user_obj)
    return render(request, "accounts/user_form.html", {"form": form, "mode": "edit", "user_obj": user_obj})


@role_required(*ADMIN_ROLES)
def user_toggle_suspend(request, pk):
    if request.method != "POST":
        return HttpResponseForbidden("This action requires confirmation.")
    user_obj = get_object_or_404(User, pk=pk)
    user_obj.is_suspended = not user_obj.is_suspended
    user_obj.save(update_fields=["is_suspended"])
    action = "suspended" if user_obj.is_suspended else "reinstated"
    log_action(request.user, "update", target=user_obj, description=f"Access {action} for {user_obj.username}.")
    messages.success(request, f"{user_obj.get_full_name() or user_obj.username} was {action}.")
    return redirect("accounts:user_list")


@login_required
def my_profile(request):
    return render(request, "accounts/profile.html", {"profile_user": request.user})
