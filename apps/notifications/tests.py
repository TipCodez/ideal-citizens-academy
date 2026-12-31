from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Guardian, Student, StudentGuardian

from .models import Delivery, Notice
from .services import notify_account, notify_notice
from .worker import drain


@override_settings(PUBLIC_BASE_URL="https://academy.example.org",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NoticeTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Academy", code="AC")
        self.other = School.objects.create(name="Other", code="OT")
        campus = Campus.objects.create(name="Main", code="M", school=self.school)
        self.head = User.objects.create_user("head", school=self.school, role="headteacher")
        self.parent = User.objects.create_user("parent", school=self.school, role="parent", email="parent@example.org")
        self.learner = User.objects.create_user("learner", school=self.school, role="student", email="kid@example.org")
        self.guardian = Guardian.objects.create(user=self.parent, school=self.school, phone="0201234567")
        for i in range(2):
            child = Student.objects.create(
                school=self.school, campus=campus, admission_number=f"AA{i}",
                date_of_birth="2014-05-10", admission_date="2025-09-01", gender="male",
                user=self.learner if not i else None,
            )
            StudentGuardian.objects.create(guardian=self.guardian, student=child, relationship="father")
        self.client.force_login(self.head)
        self.data = dict(school=self.school.pk, kind="announcement", title="Term dates",
                         audience="guardians", body="Please read <b>carefully</b>.")
        self.create = reverse("notifications:compose")

    def draft(self, **values):
        response = self.client.post(self.create, {**self.data, **values})
        self.assertEqual(response.status_code, 302)
        self.notice = Notice.objects.get()
        self.url = reverse("notifications:detail", args=[self.notice.pk])
        self.publish = reverse("notifications:publish", args=[self.notice.pk])
        self.confirm = {"revision": self.notice.updated_at.isoformat()}

    def test_draft_preview_publish_once_and_audience_isolation(self):
        self.assertContains(self.client.get(self.create), "Save and preview")
        self.draft()
        self.assertContains(self.client.get(self.url), "1 email address")
        self.assertFalse(Delivery.objects.exists())
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.publish, self.confirm).status_code, 403)
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(self.publish).status_code, 405)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.publish, self.confirm)
            self.client.post(self.publish, self.confirm)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.parent.email])
        self.assertIn("&lt;b&gt;", mail.outbox[0].alternatives[0].content)
        self.assertContains(self.client.get(self.url), "Sent: 1")
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(reverse("notifications:board")), "Term dates")
        self.assertNotContains(self.client.get(self.url), "Email status")
        self.client.force_login(self.learner)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_cannot_publish_other_school_or_stale_draft(self):
        self.client.post(self.create, {**self.data, "school": self.other.pk})
        self.assertFalse(Notice.objects.exists())
        self.draft()
        self.client.post(reverse("notifications:edit", args=[self.notice.pk]), {**self.data, "title": "Updated"})
        self.client.post(self.publish, self.confirm)
        self.assertIsNone(Notice.objects.get().published_at)
        self.client.force_login(User.objects.create_user("admin2", role="admin", school=self.other))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.publish, self.confirm).status_code, 404)

    def test_event_validation_and_separate_recipient_messages(self):
        response = self.client.post(self.create, {**self.data, "kind": "event"})
        self.assertContains(response, "Choose a future date")
        self.assertContains(response, "Enter the event location")
        when = timezone.localtime() + timedelta(days=3)
        self.draft(kind="event", audience="both", venue="Assembly hall", event_at=when.strftime("%Y-%m-%dT%H:%M"))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.publish, self.confirm)
        self.assertCountEqual([msg.to for msg in mail.outbox], [[self.parent.email], [self.learner.email]])
        for msg in mail.outbox:
            self.assertIn("Assembly hall", msg.body)
            self.assertIn(when.strftime("%d %B %Y"), msg.body)
            self.assertIn("https://academy.example.org" + self.url, msg.body)

    def test_failure_retry_rechecks_access_and_never_replays_success(self):
        self.draft(audience="both")
        self.client.post(self.publish, self.confirm)
        with patch("apps.accounts.recovery_mail.send_message", return_value=False):
            self.assertEqual(drain(), {"failed": 2})
        self.parent.is_suspended = True
        self.parent.save()
        self.assertEqual(drain(), {})
        self.assertEqual(drain(retry_failed=True), {"sent": 1, "skipped": 1})
        self.assertEqual(drain(retry_failed=True), {})
        self.assertEqual(mail.outbox[0].to, [self.learner.email])

    def test_rollback_and_duplicate_enqueues(self):
        self.draft()
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                notify_notice(self.notice)
                transaction.set_rollback(True)
        self.assertFalse(Delivery.objects.exists())
        self.assertFalse(mail.outbox)
        self.client.post(self.publish, self.confirm)
        notify_notice(self.notice)
        self.assertEqual(Delivery.objects.count(), 1)

    def test_student_address_added_after_registration(self):
        self.learner.email = ""
        self.learner.save()
        self.client.force_login(User.objects.create_user("admin", role="admin", school=self.school))
        url = reverse("accounts:user_edit", args=[self.learner.pk])
        data = {"username": self.learner.username, "role": "student", "school": self.school.pk,
                "email": "late@example.org", "is_active": "on"}
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, data).status_code, 302)
            self.client.post(url, data)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["late@example.org"])

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
                       RECOVERY_EMAIL_PROVIDER="gmail", GMAIL_SENDER_EMAIL="office@example.org",
                       GMAIL_CLIENT_ID="test", GMAIL_CLIENT_SECRET="test", GMAIL_REFRESH_TOKEN="test")
    def test_gmail_failure_then_explicit_retry(self):
        self.draft()
        self.client.post(self.publish, self.confirm)
        with patch("apps.accounts.gmail.send", side_effect=[False, True]) as send:
            self.assertEqual(drain(), {"failed": 1})
            self.assertEqual(drain(retry_failed=True), {"sent": 1})
            self.assertEqual(send.call_args.args[0], self.parent.email)
            self.assertIn("Term dates", send.call_args.args[1])
        self.assertEqual(Delivery.objects.get().attempts, 2)

    def test_account_access_email_never_includes_temporary_password(self):
        self.learner.set_temporary_password("never-include-this")
        self.learner.save()
        with self.captureOnCommitCallbacks(execute=True):
            notify_account(self.learner, temporary=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("never-include-this", mail.outbox[0].body)
        self.assertIn("Temporary portal access", mail.outbox[0].subject)
