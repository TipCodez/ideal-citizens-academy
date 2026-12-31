import base64
import json
from email import policy
from email.parser import BytesParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import local
from unittest.mock import patch
from urllib.parse import parse_qs

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from google.oauth2.credentials import Credentials
from requests import Response

from . import gmail, recovery_mail
from .models import PasswordRecovery, User


def response(status, data):
    result = Response()
    result.status_code = status
    result._content = json.dumps(data).encode()
    result.headers["Content-Type"] = "application/json"
    return result


@override_settings(
    RECOVERY_EMAIL_PROVIDER="gmail", GMAIL_SENDER_EMAIL="office@example.org",
    GMAIL_CLIENT_ID="test.apps.googleusercontent.com", GMAIL_CLIENT_SECRET="test-secret",
    GMAIL_REFRESH_TOKEN="test-refresh", PUBLIC_BASE_URL="https://example.onrender.com",
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    RESEND_API_KEY="other-service", DEFAULT_FROM_EMAIL="other@example.org",
)
class GmailDeliveryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("learner", email="learner@example.net",
                                             role="student", password="Initial-345!")
        self.start = reverse("accounts:password_reset")
        self.sent = []
        self.calls = []
        self.addCleanup(patch.stopall)
        patch.object(gmail, "_worker", local()).start()
        patch.object(recovery_mail._workers, "submit", side_effect=lambda fn, data: fn(data)).start()
        self.resend = patch.object(recovery_mail, "urlopen").start()
        self.adapter = patch("requests.adapters.HTTPAdapter.send", side_effect=self.transport).start()

    def transport(self, request, **kwargs):
        self.calls.append(request)
        if request.url == gmail.TOKEN_URL:
            return response(200, {"access_token": "test-access", "expires_in": 3600, "token_type": "Bearer"})
        self.sent.append(request)
        return response(200, {"id": "accepted"})

    def request_reset(self):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.start, {"email": self.user.email})

    def test_gmail_oauth_and_multipart_recovery(self):
        self.assertRedirects(self.request_reset(), reverse("accounts:password_reset_code"))
        self.resend.assert_not_called()
        self.assertEqual(len(self.calls), 2)
        refresh, submission = self.calls
        self.assertEqual(refresh.url, "https://oauth2.googleapis.com/token")
        params = parse_qs(refresh.body.decode() if isinstance(refresh.body, bytes) else refresh.body)
        self.assertEqual(params["grant_type"], ["refresh_token"])
        self.assertEqual(params["refresh_token"], ["test-refresh"])
        self.assertEqual(params["scope"], ["https://www.googleapis.com/auth/gmail.send"])
        self.assertEqual(submission.url, "https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
        self.assertEqual(submission.method, "POST")
        self.assertEqual(submission.headers["Authorization"], "Bearer test-access")
        raw = base64.urlsafe_b64decode(json.loads(submission.body)["raw"])
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(msg["From"].addresses[0].addr_spec, "office@example.org")
        self.assertEqual(str(msg["To"]), self.user.email)
        self.assertNotIn("Cc", msg)
        self.assertNotIn("Bcc", msg)
        self.assertNotIn(b"test-secret", raw)
        self.assertEqual(msg.get_content_type(), "multipart/alternative")
        text = msg.get_body(("plain",)).get_content()
        html = msg.get_body(("html",)).get_content()
        link = text.splitlines()[1]
        self.assertTrue(link.startswith("https://example.onrender.com/accounts/reset-password/"))
        code = text.split("reset page: ")[1][:6]
        self.assertIn(link, html)
        self.assertIn(code, html)
        self.assertRedirects(self.client.post(reverse("accounts:password_reset_code"), {"code": code}),
                             reverse("accounts:password_reset_confirm"))

    def test_cached_credentials_and_one_refresh_after_unauthorized(self):
        def reject_first(request, **kwargs):
            result = self.transport(request, **kwargs)
            if request.url == gmail.SEND_URL and len(self.sent) == 1:
                return response(401, {})
            return result

        self.adapter.side_effect = reject_first
        for recipient in ("one@example.org", "two@example.org"):
            gmail.send(recipient, "Subject", "Body", "<p>Body</p>")
        self.assertEqual([r.url for r in self.calls], [
            gmail.TOKEN_URL, gmail.SEND_URL, gmail.TOKEN_URL, gmail.SEND_URL, gmail.SEND_URL,
        ])

    def test_no_cross_provider_fallback_or_secret_logging(self):
        self.adapter.side_effect = [
            response(400, {"error": "invalid_grant", "error_description": "private-content"}),
        ]
        with self.assertLogs("apps.accounts.gmail", level="ERROR") as logs:
            self.assertRedirects(self.request_reset(), reverse("accounts:password_reset_code"))
        self.resend.assert_not_called()
        details = " ".join(logs.output)
        self.assertIn("authorization failed", details)
        for secret in ["test-refresh", "test-secret", self.user.email, "private-content"]:
            self.assertNotIn(secret, details)

    def test_rejection_does_not_resend(self):
        self.adapter.side_effect = [
            response(200, {"access_token": "test-access", "expires_in": 3600}),
            response(429, {"error": "private-content"}),
        ]
        with self.assertLogs("apps.accounts.gmail", level="ERROR") as logs:
            self.request_reset()
        self.assertIn("HTTP 429", logs.output[0])
        self.assertNotIn("private-content", logs.output[0])
        self.assertEqual(self.adapter.call_count, 2)
        self.resend.assert_not_called()

    def test_missing_credentials_and_unconfigured_provider(self):
        for key, value in [
            ("GMAIL_CLIENT_ID", ""), ("GMAIL_REFRESH_TOKEN", ""), ("GMAIL_CLIENT_SECRET", ""),
            ("GMAIL_SENDER_EMAIL", "bad-address"), ("RECOVERY_EMAIL_PROVIDER", "typo"),
        ]:
            with self.settings(**{key: value}):
                self.assertContains(self.request_reset(), "Email recovery is unavailable")
        self.adapter.assert_not_called()
        self.resend.assert_not_called()
        self.assertFalse(PasswordRecovery.objects.exists())


class GmailSetupTests(SimpleTestCase):
    @patch.dict("os.environ", {"RENDER": ""})
    @patch("google_auth_oauthlib.flow.InstalledAppFlow.run_local_server")
    def test_requires_desktop_client_and_offline_access(self, authorize):
        with TemporaryDirectory() as folder, self.settings(BASE_DIR=Path(folder)):
            client = Path(folder) / "client.json"
            args = ["authorize_gmail", "--client", str(client), "--sender", "school@example.org"]
            client.write_text('{"web":{}}')
            with self.assertRaisesMessage(CommandError, "Desktop"):
                call_command(*args, stdout=StringIO())
            authorize.assert_not_called()
            client.write_text(json.dumps({"installed": {
                "client_id": "test.apps.googleusercontent.com", "client_secret": "fake-secret",
            }}))
            authorize.return_value = Credentials(token="temporary", scopes=[gmail.SCOPE])
            with self.assertRaisesMessage(CommandError, "offline"):
                call_command(*args, stdout=StringIO())
            self.assertFalse((Path(folder) / ".env.gmail").exists())

    @patch.dict("os.environ", {"RENDER": ""})
    @patch("google_auth_oauthlib.flow.InstalledAppFlow.run_local_server")
    def test_private_import_file_and_no_overwrite(self, authorize):
        authorize.return_value = Credentials(token="short-lived", refresh_token="fake-refresh", scopes=[gmail.SCOPE])
        with TemporaryDirectory() as folder, self.settings(BASE_DIR=Path(folder)):
            client = Path(folder) / "client.json"
            client.write_text(json.dumps({"installed": {
                "client_id": "test.apps.googleusercontent.com", "client_secret": "fake-secret",
            }}))
            output = StringIO()
            args = ["authorize_gmail", "--client", str(client), "--sender", "school@example.org"]
            call_command(*args, stdout=output)
            self.assertEqual(authorize.call_args.kwargs["host"], "127.0.0.1")
            self.assertEqual(authorize.call_args.kwargs["access_type"], "offline")
            data = (Path(folder) / ".env.gmail").read_text()
            self.assertIn("GMAIL_REFRESH_TOKEN=fake-refresh", data)
            self.assertIn("RECOVERY_EMAIL_PROVIDER=gmail", data)
            self.assertNotIn("short-lived", data)
            self.assertNotIn("fake-refresh", output.getvalue())
            self.assertNotIn("fake-secret", output.getvalue())
            with self.assertRaises(CommandError):
                call_command(*args, stdout=output)
            authorize.assert_called_once()
