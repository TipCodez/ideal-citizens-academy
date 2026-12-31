from django.contrib.auth import logout
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse


class PortalAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated:
            if request.session.get("portal_generation", 0) != user.session_generation:
                logout(request)
                return redirect("accounts:login")
            if user.is_suspended and request.path_info != reverse("accounts:logout"):
                logout(request)
                return HttpResponseForbidden("Account suspended.")
            if user.temporary_password_expired:
                logout(request)
                return redirect("accounts:login")
            if user.must_change_password and request.path_info not in {
                reverse("accounts:change_password"), reverse("accounts:logout"),
            }:
                return redirect("accounts:change_password")
        return self.get_response(request)
