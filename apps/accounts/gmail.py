"""Send individual messages through one school-authorized Gmail mailbox."""
import base64
import logging
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr, formatdate, make_msgid
from threading import local

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.views.decorators.debug import sensitive_variables
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from requests.exceptions import RequestException

SCOPE = "https://www.googleapis.com/auth/gmail.send"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
logger = logging.getLogger(__name__)
_worker = local()


def configured():
    try:
        validate_email(settings.GMAIL_SENDER_EMAIL)
    except ValidationError:
        return False
    return bool(settings.GMAIL_CLIENT_ID and settings.GMAIL_CLIENT_SECRET and settings.GMAIL_REFRESH_TOKEN)


def _session():
    # Each mail worker owns its session. Google Auth refreshes the access token
    # before expiry and can refresh once on an authentication rejection.
    if not hasattr(_worker, "session"):
        credentials = Credentials(
            token=None, refresh_token=settings.GMAIL_REFRESH_TOKEN,
            token_uri=TOKEN_URL, client_id=settings.GMAIL_CLIENT_ID,
            client_secret=settings.GMAIL_CLIENT_SECRET, scopes=[SCOPE],
        )
        _worker.session = AuthorizedSession(credentials, max_refresh_attempts=1)
    return _worker.session


@sensitive_variables()
def send(address, subject, text, html):
    if not configured():
        logger.error("Missing Gmail mail configuration.")
        return False
    validate_email(address)
    message = EmailMessage(policy=SMTP)
    message["From"] = formataddr((settings.BRAND["name"], settings.GMAIL_SENDER_EMAIL))
    message["To"] = address
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = make_msgid(domain=settings.GMAIL_SENDER_EMAIL.rsplit("@", 1)[1])
    message["Subject"] = subject
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    try:
        response = _session().post(
            SEND_URL, json={"raw": raw}, timeout=10, max_allowed_time=30, allow_redirects=False,
        )
    except RefreshError:
        logger.error("Gmail authorization failed. Check the OAuth client and reauthorize the school sender.")
        return False
    except (TransportError, RequestException):
        logger.error("Gmail transport failed. Check connectivity.")
        return False
    if not 200 <= response.status_code < 300:
        logger.error("Gmail rejected mail (HTTP %s). Check API access and sending limits.",
                     response.status_code)
        return False
    return True
