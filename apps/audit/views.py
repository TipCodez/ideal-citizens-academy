from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from .models import AuditLog
from apps.accounts.permissions import AUDIT_ROLES, role_required


@role_required(*AUDIT_ROLES)
def audit_list(request):
    action = request.GET.get("action", "")
    logs = AuditLog.objects.select_related("actor").all()
    if not (request.user.is_superuser or request.user.role == "super_admin"):
        logs = logs.filter(Q(actor__school_id=request.user.school_id) | Q(actor__isnull=True))
    if action:
        logs = logs.filter(action=action)

    paginator = Paginator(logs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "page_obj": page_obj,
        "action": action,
        "actions": AuditLog.Action.choices,
        "total": logs.count(),
    }
    return render(request, "audit/audit_list.html", context)
