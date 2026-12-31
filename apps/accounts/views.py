from django.contrib import messages
from django.db import models, transaction
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.http import HttpResponseForbidden

from apps.audit.utils import log_action
from apps.notifications.services import notify_account

from .forms import BrandedAuthenticationForm, UserForm
from .models import User
from .permissions import ADMIN_ROLES, role_required
from .provisioning import reconcile_login


class BrandedLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = BrandedAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        # Students sign out first. Staff can still use the existing sign-in form.
        if request.user.is_authenticated and request.user.role == "student":
            return redirect("dashboard:home")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        reconcile_login(form.get_user())
        response = super().form_valid(form)
        log_action(self.request.user, "login", target=self.request.user, description="User signed in.")
        if self.request.user.must_change_password:
            return redirect("accounts:change_password")
        return response


def logout_view(request):
    if request.user.is_authenticated:
        log_action(request.user, "logout", target=request.user, description="User signed out.")
    auth_logout(request)
    return redirect("accounts:login")


def _managed_users(actor):
    users = User.objects.select_related("school", "campus")
    if actor.is_superuser or actor.role == "super_admin":
        return users
    if not actor.school_id:
        return users.none()
    return users.filter(school_id=actor.school_id, is_superuser=False, is_staff=False).exclude(role="super_admin")


@role_required(*ADMIN_ROLES)
def user_list(request):
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    scoped = _managed_users(request.user)
    users = scoped
    if q:
        users = users.filter(username__icontains=q) | users.filter(first_name__icontains=q) | users.filter(last_name__icontains=q) | users.filter(email__icontains=q)
    if role:
        users = users.filter(role=role)
    context = {
        "users": users.order_by("first_name", "last_name"),
        "q": q,
        "role": role,
        "roles": User._meta.get_field("role").choices,
        "total": scoped.count(),
        "active_count": scoped.filter(is_active=True, is_suspended=False).count(),
        "inactive_count": scoped.filter(models.Q(is_active=False) | models.Q(is_suspended=True)).count(),
        "password_missing_count": sum(not user.has_usable_password() for user in users),
    }
    return render(request, "accounts/user_list.html", context)


@role_required(*ADMIN_ROLES)
@sensitive_post_parameters("password", "confirm_password")
@transaction.atomic
def user_create(request):
    if request.method == "POST":
        form = UserForm(request.POST, request.FILES, actor=request.user)
        if form.is_valid():
            user = form.save()
            if form.student_record:
                log_action(request.user, "update", form.student_record, f"Connected student login #{user.pk}.")
            else:
                reconcile_login(user)
            notify_account(user)
            log_action(request.user, "create", target=user, description=f"Created user {user.username}.")
            messages.success(request, f"User “{user.get_full_name() or user.username}” was created.")
            return redirect("accounts:user_list")
    else:
        form = UserForm(actor=request.user)
    return render(request, "accounts/user_form.html", {"form": form, "mode": "create"})


@role_required(*ADMIN_ROLES)
@sensitive_post_parameters("password", "confirm_password")
@transaction.atomic
def user_edit(request, pk):
    users = _managed_users(request.user)
    if request.method == "POST":
        users = users.select_for_update(of=("self",))
    user_obj = get_object_or_404(users, pk=pk)
    if request.method == "POST":
        form = UserForm(request.POST, request.FILES, instance=user_obj, actor=request.user)
        if form.is_valid():
            user_obj = form.save()
            if form.student_record:
                log_action(request.user, "update", form.student_record, f"Connected student login #{user_obj.pk}.")
                messages.success(request, "Student record connected. The student can refresh their portal.")
            if form.cleaned_data.get("password") and user_obj.role in {"parent", "student"}:
                notify_account(user_obj, temporary=True)
            elif "email" in form.changed_data:
                notify_account(user_obj)
            log_action(request.user, "update", target=user_obj, description=f"Updated user {user_obj.username}.")
            messages.success(request, f"User “{user_obj.get_full_name() or user_obj.username}” was updated.")
            return redirect("accounts:user_list")
    else:
        form = UserForm(instance=user_obj, actor=request.user)
    return render(request, "accounts/user_form.html", {"form": form, "mode": "edit", "user_obj": user_obj})


@role_required(*ADMIN_ROLES)
def user_toggle_suspend(request, pk):
    if request.method != "POST":
        return HttpResponseForbidden("This action requires confirmation.")
    user_obj = get_object_or_404(_managed_users(request.user), pk=pk)
    user_obj.is_suspended = not user_obj.is_suspended
    user_obj.save(update_fields=["is_suspended"])
    action = "suspended" if user_obj.is_suspended else "reinstated"
    log_action(request.user, "update", target=user_obj, description=f"Access {action} for {user_obj.username}.")
    messages.success(request, f"{user_obj.get_full_name() or user_obj.username} was {action}.")
    return redirect("accounts:user_list")


@login_required
def my_profile(request):
    if request.user.role == "student":
        return redirect("dashboard:personal")
    return render(request, "accounts/profile.html", {"profile_user": request.user})
