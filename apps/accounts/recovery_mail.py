"""Send password recovery mail over HTTPS on Render, without exposing tokens to logs."""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.views.decorators.debug import sensitive_variables

logger = logging.getLogger(__name__)
_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="recovery-mail")
_slots = BoundedSemaphore(32)


def configured():
    return (
        settings.PUBLIC_BASE_URL.startswith("https://") or
        (settings.DEBUG and settings.PUBLIC_BASE_URL.startswith("http://"))
    ) and (
        settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
        or bool(settings.RESEND_API_KEY and settings.DEFAULT_FROM_EMAIL)
    )


@sensitive_variables()
def _deliver(payload):
    try:
        request = Request(
            "https://api.resend.com/emails", data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}",
                     "Content-Type": "application/json", "User-Agent": "ICA-SMS/1.0"},
        )
        with urlopen(request, timeout=10) as response:
            if not 200 <= response.status < 300:
                logger.error("Password recovery email was rejected.")
    except Exception:
        # Never log message content, provider response bodies or recipient addresses.
        logger.error("Password recovery email delivery failed. Check sender and provider settings.")
    finally:
        _slots.release()


@sensitive_variables()
def deliver(address, link, code):
    subject = "Reset your Ideal Citizens Academy password"
    body = (
        f"Open this link to choose a new password:\n{link}\n\n"
        f"Or enter this verification code on the reset page: {code}\n\n"
        "Both options expire in 15 minutes. Only the most recent email will work. "
        "Never share this link or code. If you didn't request a reset, ignore this email."
    )
    html = render_to_string("accounts/recovery_email.html", {"link": link, "code": code})
    if settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend":
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [address], html_message=html)
        return
    if not _slots.acquire(blocking=False):
        logger.error("Password recovery mail queue full.")
        return
    _workers.submit(_deliver, {"from": settings.DEFAULT_FROM_EMAIL, "to": [address],
                               "subject": subject, "text": body, "html": html})
