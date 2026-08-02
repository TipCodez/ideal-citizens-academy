from .middleware import get_current_request


def log_action(actor, action, target=None, description=""):
    """Create an AuditLog entry. Import lazily to avoid app-loading order issues."""
    from .models import AuditLog

    ip = None
    request = get_current_request()
    if request is not None:
        ip = request.META.get("REMOTE_ADDR")

    AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        target_type=target.__class__.__name__ if target is not None else "",
        target_repr=str(target)[:255] if target is not None else "",
        description=description[:500],
        ip_address=ip,
    )
