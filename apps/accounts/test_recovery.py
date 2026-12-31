import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from .models import PasswordRecovery, User


@override_settings(PUBLIC_BASE_URL="https://academy.example.org", DEFAULT_FROM_EMAIL="school@example.org",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RecoveryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "teacher", email="teacher@example.org", password="Original-login-492#", role="teacher",
        )
        self.request = reverse("accounts:password_reset")
        self.verify = reverse("accounts:password_reset_code")
        self.confirm = reverse("accounts:password_reset_confirm")
        self.complete = reverse("accounts:password_reset_complete")
        self.password = "Private-new-2193!"
        self.data = {"new_password1": self.password, "new_password2": self.password}

    def send(self, email):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.request, {"email": email})

    def start(self):
        response = self.send(self.user.email.upper())
        self.assertRedirects(response, self.verify)
        message = mail.outbox[-1]
        self.assertEqual(message.to, [self.user.email])
        link = urlsplit(re.search(r"https://\S+", message.body)[0])
        self.assertEqual(link.netloc, "academy.example.org")
        code = re.search(r"code on the reset page: (\d{6})", message.body)[1]
        self.assertIn(link.geturl(), message.alternatives[0].content)
        self.assertIn(code, message.alternatives[0].content)
        self.assertNotEqual(code, PasswordRecovery.objects.get().code_digest)
        return link, code

    @override_settings(ALLOWED_HOSTS=["academy.example.org"], CSRF_COOKIE_SECURE=True)
    def test_https_recovery_requires_valid_csrf_and_same_site_submission(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="academy.example.org")
        page = client.get(self.request, secure=True)
        self.assertContains(page, '<meta name="referrer" content="same-origin">')
        origin = "https://academy.example.org"
        data = {"email": self.user.email}
        self.assertEqual(client.post(self.request, data, secure=True, HTTP_ORIGIN=origin).status_code, 403)
        data["csrfmiddlewaretoken"] = page.context["csrf_token"]
        for foreign in ["https://other.example.org", "null"]:
            response = client.post(self.request, data, secure=True, HTTP_ORIGIN=foreign)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(PasswordRecovery.objects.exists())

        # On HTTPS Django checks the Referer when the browser omits Origin.
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(self.request, data, secure=True, HTTP_REFERER=origin + self.request)
        self.assertRedirects(response, self.verify, fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"code on the reset page: (\d{6})", mail.outbox[0].body)[1]
        for path, fields, destination in [
            (self.verify, {"code": code}, self.confirm),
            (self.confirm, self.data, self.complete),
        ]:
            page = client.get(path, secure=True)
            self.assertContains(page, '<meta name="referrer" content="same-origin">')
            response = client.post(
                path, {**fields, "csrfmiddlewaretoken": page.context["csrf_token"]},
                secure=True, HTTP_ORIGIN=origin,
            )
            self.assertRedirects(response, destination, fetch_redirect_response=False)

    def test_link_on_second_device_and_single_use(self):
        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, "Forgot password?")
        self.assertContains(login, 'aria-controls="id_password"')
        self.assertContains(login, 'class="ica-password-toggle"', count=1)
        self.assertContains(login, self.request)
        self.assertContains(self.client.get(self.request), "Send reset email")
        self.assertEqual(self.client.post(self.request, {"email": "invalid"}).status_code, 200)
        link, code = self.start()
        second = Client()
        self.assertContains(second.get(link.path), "verify-link")
        response = second.post(link.path, {"token": link.fragment})
        self.assertRedirects(response, self.confirm)
        page = second.get(self.confirm)
        self.assertContains(page, 'class="ica-password-toggle"', count=2)
        self.assertContains(page, 'aria-controls="id_new_password1"')
        self.assertContains(page, 'aria-controls="id_new_password2"')
        self.assertNotContains(self.client.get(self.verify), 'class="ica-password-toggle"')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertRedirects(second.post(self.confirm, self.data), self.complete)
        self.assertNotIn("_auth_user_id", second.session)
        self.assertContains(self.client.post(self.verify, {"code": code}), "incorrect or expired")
        self.assertContains(second.post(link.path, {"token": link.fragment}), "expired")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))
        self.assertFalse(AuditLog.objects.filter(description__contains=self.password).exists())
        self.assertTrue(second.login(username=self.user.username, password=self.password))

    def test_code_is_one_time_and_clears_expired_temporary_password(self):
        self.user.set_temporary_password("Expired-421!")
        self.user.temporary_password_expires_at = timezone.now() - timedelta(minutes=1)
        self.user.save()
        link, code = self.start()
        old_session = self.client.session.session_key
        self.assertRedirects(self.client.post(self.verify, {"code": code}), self.confirm)
        self.assertNotEqual(old_session, self.client.session.session_key)
        self.assertEqual(PasswordRecovery.objects.get().code_digest, "")
        self.assertContains(self.client.post(self.confirm, {"new_password1": "short", "new_password2": "short"}),
                            "too short")
        self.assertRedirects(self.client.post(self.confirm, self.data), self.complete)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.temporary_password_expires_at)
        self.assertFalse(self.user.must_change_password)
        self.assertContains(Client().post(link.path, {"token": link.fragment}), "expired")

    def test_ineligible_and_unknown_requests_are_indistinguishable(self):
        for name, fields in [
            ("inactive", {"is_active": False}), ("suspended", {"is_suspended": True}),
            ("unissued", {"password": None}), ("duplicate", {"email": self.user.email}),
        ]:
            fields.setdefault("password", "Account-321!")
            fields.setdefault("email", name + "@example.org")
            User.objects.create_user(name, **fields)
        for email in ["unknown@example.org", "inactive@example.org", "suspended@example.org",
                      "unissued@example.org", self.user.email]:
            self.assertRedirects(self.send(email), self.verify)
            self.assertContains(self.client.post(self.verify, {"code": "123456"}), "incorrect or expired")
        self.assertEqual(mail.outbox, [])

    def test_rate_limits_resend_and_wrong_code_attempts(self):
        link, code = self.start()
        self.send(self.user.email)
        self.assertEqual(len(mail.outbox), 1)
        bad = "000000" if code != "000000" else "000001"
        for _ in range(5):
            self.assertContains(self.client.post(self.verify, {"code": bad}), "incorrect or expired")
        self.assertContains(self.client.post(self.verify, {"code": code}), "incorrect or expired")
        for _ in range(6):
            PasswordRecovery.objects.update(requested_at=timezone.now()-timedelta(minutes=2))
            self.send(self.user.email)
        self.assertEqual(len(mail.outbox), 5)
        self.assertContains(self.client.post(link.path, {"token": link.fragment}), "expired")

    def test_expiry_and_unauthorized_completion(self):
        self.assertContains(self.client.post(self.confirm, self.data), "expired")
        link, code = self.start()
        PasswordRecovery.objects.update(requested_at=timezone.now()-timedelta(minutes=16))
        self.assertContains(self.client.post(link.path, {"token": link.fragment}), "expired")
        self.assertContains(self.client.post(self.verify, {"code": code}), "incorrect or expired")

    def test_email_or_status_changes_revoke_outstanding_requests(self):
        link, code = self.start()
        self.assertContains(self.client.post(link.path, {"token": "invalid"}), "expired")
        self.assertRedirects(Client().post(link.path, {"token": link.fragment}), self.confirm)
        User.objects.filter(pk=self.user.pk).update(email="different@example.org")
        self.assertContains(self.client.post(link.path, {"token": link.fragment}), "expired")
        self.assertContains(self.client.post(self.verify, {"code": code}), "incorrect or expired")
        User.objects.filter(pk=self.user.pk).update(email=self.user.email)
        self.assertRedirects(self.client.post(self.verify, {"code": code}), self.confirm)
        User.objects.filter(pk=self.user.pk).update(is_suspended=True)
        self.assertContains(self.client.post(self.confirm, self.data), "expired")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", RECOVERY_EMAIL_PROVIDER="resend",
                       RESEND_API_KEY="")
    def test_unconfigured_sender_gives_actionable_error(self):
        result = self.client.post(self.request, {"email": self.user.email})
        self.assertContains(result, "Email recovery is unavailable")
        self.assertFalse(PasswordRecovery.objects.exists())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", RECOVERY_EMAIL_PROVIDER="resend",
                       RESEND_API_KEY="test-only")
    @patch("apps.accounts.recovery_mail.urlopen")
    @patch("apps.accounts.recovery_mail._workers.submit", side_effect=lambda fn, data: fn(data))
    def test_https_mail_delivery(self, submit, post):
        post.return_value.__enter__.return_value.status = 200
        self.assertRedirects(self.send(self.user.email), self.verify)
        request = post.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.resend.com/emails")
        self.assertIn(b"teacher@example.org", request.data)
        self.assertIn(b"https://academy.example.org/accounts/reset-password/", request.data)
        self.assertIn(b"verification code", request.data)
