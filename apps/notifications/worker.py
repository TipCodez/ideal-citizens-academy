"""One background drain per web process; shared, atomically claimed database rows."""
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import close_old_connections
from django.db.models import F
from django.template.loader import render_to_string
from django.utils import timezone

from apps.accounts import recovery_mail

from .messages import message_for
from .models import Delivery

logger = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="school-mail")
_lock = Lock()
_running = False
_requested = False
State = Delivery.State


def _send(item):
    try:
        message = message_for(item)
    except ObjectDoesNotExist:
        return State.SKIPPED
    if not message:
        return State.SKIPPED
    if not recovery_mail.configured():
        return State.FAILED
    title, body, path = message
    school = item.school.name
    subject = " ".join(f"{school}: {title}".splitlines())
    link = settings.PUBLIC_BASE_URL + path if path else ""
    text = f"{school}\n\n{body}"
    if link:
        text += f"\n\nOpen school portal: {link}"
    html = render_to_string("notifications/email.html", {
        "school": school, "title": title, "body": body, "link": link,
    })
    return State.SENT if recovery_mail.send_message(item.email, subject, text, html) else State.FAILED


def drain(*, retry_failed=False, school_id=None):
    states = [State.PENDING]
    if retry_failed:
        states.append(State.FAILED)
    queue = Delivery.objects.filter(state__in=states)
    if school_id is not None:
        queue = queue.filter(school_id=school_id)
    counts = {}
    cursor = 0
    while ids := list(queue.filter(pk__gt=cursor).order_by("pk").values_list("pk", flat=True)[:100]):
        cursor = ids[-1]
        for pk in ids:
            if not queue.filter(pk=pk).update(state=State.SENDING, attempts=F("attempts") + 1,
                                               updated_at=timezone.now()):
                continue
            try:
                item = Delivery.objects.select_related("school").get(pk=pk)
                state = _send(item)
            except Exception:
                logger.error("School email attempt failed for delivery #%s.", pk)
                state = State.FAILED
            Delivery.objects.filter(pk=pk).update(state=state, updated_at=timezone.now())
            counts[state] = counts.get(state, 0) + 1
    return counts


def _run():
    global _running, _requested
    while True:
        with _lock:
            if not _requested:
                _running = False
                return
            _requested = False
        try:
            close_old_connections()
            drain()
        except Exception:
            logger.error("School email worker stopped. Check database and run send_notifications.")
        finally:
            close_old_connections()


def schedule():
    global _running, _requested
    if settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend":
        drain()
        return
    with _lock:
        _requested = True
        if not _running:
            _pool.submit(_run)
            _running = True
