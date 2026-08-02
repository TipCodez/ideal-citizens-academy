from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden


ADMIN_ROLES = {"super_admin", "admin"}
SCHOOL_LEADERSHIP_ROLES = {"super_admin", "admin", "headteacher"}
ACADEMIC_MANAGEMENT_ROLES = {"super_admin", "admin", "headteacher", "academic_officer"}
ADMISSIONS_ROLES = {"super_admin", "admin", "headteacher", "academic_officer", "receptionist"}
TEACHING_ROLES = {"teacher", "class_teacher"}
AUDIT_ROLES = {"super_admin", "admin", "headteacher", "auditor"}


def has_role(user, *roles):
    return bool(user.is_authenticated and (user.is_superuser or user.role in roles))


def role_required(*roles):
    """Require authentication and return 403 for authenticated users outside the allowed roles."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            if not has_role(request.user, *roles):
                return HttpResponseForbidden("You do not have permission to access this page.")
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator
