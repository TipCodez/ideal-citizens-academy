from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.organisations.models import Campus, School
from apps.students.models import Guardian, Student, StudentGuardian
from .models import User
from .provisioning import plan, provision_family


class PortalTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Central", code="ICA")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="M")
        self.head = User.objects.create_user("head", school=self.school, role="headteacher")
        self.admin = User.objects.create_user("admin", school=self.school, role="admin")
        self.learner = Student.objects.create(
            first_name="Kofi", last_name="Mensah", school=self.school, campus=self.campus,
            gender="male", admission_number="ICA/2026/001", admission_date="2026-01-01", date_of_birth="2018-09-20",
        )
        self.guardian = Guardian.objects.create(
            first_name="Akua", last_name="Mensah", phone="123456789", email="akua@example.org", school=self.school,
        )
        StudentGuardian.objects.create(student=self.learner, guardian=self.guardian, relationship="mother")
        self.url = reverse("accounts:portal_access")
        self.change = reverse("accounts:change_password")
        self.login = reverse("accounts:login")
        self.client.force_login(self.head)

    def family(self):
        provision_family(self.learner, self.head)
        self.guardian.refresh_from_db()
        return self.learner.user, self.guardian.user

    def issue(self, account):
        return self.client.post(reverse("accounts:issue_password", args=[account.pk]), {"confirm": "yes"})

    def test_first_login_is_gated_and_password_is_shown_once(self):
        user, parent = self.family()
        page = self.client.get(self.url, {"student": self.learner.pk})
        self.assertContains(page, parent.username)
        self.assertContains(page, user.username)
        response = self.issue(user)
        temporary = response.context["temporary_password"]
        self.assertContains(response, temporary)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(self.client.get(self.url), temporary)
        self.assertFalse(AuditLog.objects.filter(description__contains=temporary).exists())
        self.assertEqual(self.issue(user).status_code, 403)
        self.client.logout()
        login = self.client.post(self.login, {"username": user.username.lower(), "password": temporary})
        self.assertRedirects(login, self.change)
        self.assertContains(self.client.get(self.change), 'class="ica-password-toggle"', count=3)
        self.assertRedirects(self.client.get("/"), self.change)
        self.assertRedirects(self.client.post(reverse("accounts:profile")), self.change)
        change = {"old_password": temporary, "new_password1": temporary, "new_password2": temporary}
        self.assertContains(self.client.post(self.change, change), "different from")
        new = "Confident-Student-329#"
        change.update(new_password1=new, new_password2=new)
        home = self.client.post(self.change, change, follow=True)
        self.assertEqual(home.context["learner"], self.learner)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)
        self.assertIsNone(user.temporary_password_expires_at)
        self.assertFalse(user.check_password(temporary))
        self.assertTrue(user.check_password(new))
        self.client.force_login(self.head)
        self.assertEqual(self.issue(user).status_code, 403)

    def test_expired_password_invalidates_session_and_allows_reissue(self):
        user, parent = self.family()
        old = self.issue(parent).context["temporary_password"]
        self.client.logout()
        credentials = {"username": parent.email, "password": old}
        self.assertRedirects(self.client.post(self.login, credentials), self.change)
        User.objects.filter(pk=parent.pk).update(temporary_password_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertRedirects(self.client.get("/"), self.login)
        self.assertContains(self.client.post(self.login, credentials), "expired")
        self.client.force_login(self.head)
        self.assertNotEqual(old, self.issue(parent).context["temporary_password"])

    def test_staff_scope_and_verified_recipient(self):
        user, parent = self.family()
        url = reverse("accounts:issue_password", args=[user.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 400)
        self.client.force_login(User.objects.create_user("front", role="receptionist", school=self.school))
        self.assertEqual(self.issue(user).status_code, 403)
        foreign = School.objects.create(name="Foreign", code="F")
        self.client.force_login(User.objects.create_user("outsider", role="admin", school=foreign))
        self.assertEqual(self.client.get(self.url, {"school": self.school.pk}).status_code, 404)
        self.assertEqual(self.issue(parent).status_code, 404)
        self.assertEqual(self.client.get(reverse("accounts:user_edit", args=[user.pk])).status_code, 404)
        self.client.force_login(self.head)
        User.objects.filter(pk=user.pk).update(is_suspended=True)
        self.assertEqual(self.issue(user).status_code, 403)
        Student.objects.filter(pk=self.learner.pk).update(status="withdrawn")
        self.assertEqual(self.issue(parent).status_code, 404)

    def test_existing_verified_logins_reconcile_without_password_reset(self):
        for profile, role, username, extra in [
            (self.learner, "student", self.learner.admission_number, {}),
            (self.guardian, "parent", "existing", {"email": self.guardian.email, "phone": self.guardian.phone}),
        ]:
            user = User.objects.create_user(
                username, role=role, first_name=profile.first_name, last_name=profile.last_name,
                school=self.school, password="Already-Verified-435!", **extra,
            )
            self.client.logout()
            self.assertRedirects(self.client.post(self.login, {
                "username": username, "password": "Already-Verified-435!",
            }), "/")
            profile.refresh_from_db()
            self.assertEqual(profile.user, user)
            self.assertEqual(profile.user.password, user.password)
        self.family()
        self.assertEqual(User.objects.filter(role__in=["student", "parent"]).count(), 2)

    def test_backfill_is_dry_by_default_and_repeatable(self):
        def run(*args):
            out = StringIO()
            call_command("provision_portals", "--school", "ICA", *args, stdout=out)
            return out.getvalue()

        self.assertIn("Dry run", run())
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(run("--apply").count("create=1"), 2)
        self.assertEqual(run("--apply").count("create=0"), 2)
        self.assertEqual(User.objects.count(), 4)
        self.assertFalse(Guardian.objects.get().user.has_usable_password())

    def test_multiple_contacts_and_conflicting_username_require_review(self):
        User.objects.create_user(self.learner.admission_number, role="student", school=self.school, first_name="Other")
        Guardian.objects.create(first_name="Other", last_name="Family", phone=self.guardian.phone, school=self.school)
        self.assertEqual([r.action for r in provision_family(self.learner, self.head)], ["review", "review"])
        self.assertIsNone(Student.objects.get().user)
        self.assertIsNone(Guardian.objects.get(pk=self.guardian.pk).user)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url), "Review record")

    def test_only_admin_can_process_selected_records_and_unlink_persists(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("accounts:user_create")), 'class="ica-password-toggle"', count=2)
        self.client.force_login(self.head)
        data = {"profile": f"student:{self.learner.pk}"}
        self.assertEqual(self.client.post(self.url, data).status_code, 403)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.learner.refresh_from_db()
        self.assertIsNotNone(self.learner.user_id)
        self.assertIsNone(Guardian.objects.get().user)
        student = self.learner
        response = self.client.post(reverse("students:student_edit", args=[student.pk]), {
            "school": self.school.pk, "campus": self.campus.pk, "first_name": student.first_name,
            "last_name": student.last_name, "admission_number": student.admission_number,
            "date_of_birth": student.date_of_birth, "gender": student.gender, "admission_date": student.admission_date,
            "status": "active", "user": "",
        })
        self.assertEqual(response.status_code, 302)
        student.refresh_from_db()
        self.assertIsNone(student.user_id)
        self.assertEqual(plan(student).action, "review")

    def test_same_admission_number_in_another_school_never_reuses_account(self):
        other = School.objects.create(name="Other", code="O")
        existing = User.objects.create_user(
            self.learner.admission_number, role="student", school=other, first_name="Kofi", last_name="Mensah",
        )
        new, _ = self.family()
        self.assertNotEqual(existing.pk, new.pk)
        self.assertEqual(new.username, f"{existing.username}.school{self.school.pk}")
        self.assertEqual(new.school, self.school)

    def test_unmatched_logins_are_visible_only_to_their_own_administrators(self):
        User.objects.create_user("unattached", role="student", school=self.school)
        User.objects.create_user("other-parent", role="parent", school=School.objects.create(name="Other", code="Z"))
        self.assertEqual(self.client.get(self.url, {"kind": "orphan"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url), "Review 1 unmatched login")
        page = self.client.get(self.url, {"kind": "orphan"})
        self.assertContains(page, "unattached")
        self.assertNotContains(page, "other-parent")
        self.assertNotContains(page, "Issue temporary password")
        self.assertEqual(self.client.post(self.url + "?kind=orphan").status_code, 403)

    def test_student_login_creation_requires_a_verified_record(self):
        self.client.force_login(self.admin)
        url = reverse("accounts:user_create")
        data = {"username": "custom-login", "role": "student", "school": self.school.pk,
                "first_name": "Kofi", "last_name": "Mensah", "is_active": "on",
                "password": "Test.pass-439!", "confirm_password": "Test.pass-439!"}
        self.assertContains(self.client.post(url, data), "Enter a unique admission number")
        self.assertFalse(User.objects.filter(username=data["username"]).exists())
        data["admission_number"] = self.learner.admission_number
        self.assertRedirects(self.client.post(url, data), reverse("accounts:user_list"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.user.username, data["username"])
        self.assertContains(self.client.post(url, {**data, "username": "copy"}), "already has a login")
        self.assertFalse(User.objects.filter(username="copy").exists())

    def test_admin_repairs_existing_session_and_cannot_take_over_blocked_or_foreign_records(self):
        account = User.objects.create_user("custom", role="student", school=self.school)
        student_session = Client()
        student_session.force_login(account)
        self.assertContains(student_session.get("/my/profile/"), "Check access")
        self.client.force_login(self.admin)
        url = reverse("accounts:user_edit", args=[account.pk])
        data = {"username": account.username, "role": "student", "school": self.school.pk,
                "first_name": "Kofi", "last_name": "Mensah", "is_active": "on",
                "admission_number": self.learner.admission_number}
        campus = Campus.objects.create(school=self.school, name="Second", code="S")
        for invalid in ({"campus": campus.pk}, {"last_name": "Other"},
                        {"school": School.objects.create(name="Other", code="OT").pk}):
            self.assertEqual(self.client.post(url, {**data, **invalid}).status_code, 200)
            self.assertIsNone(Student.objects.get().user_id)
        self.learner.portal_link_blocked = True
        self.learner.save()
        self.assertContains(self.client.post(url, data), "Review the student")
        self.learner.refresh_from_db()
        self.assertIsNone(self.learner.user_id)
        self.learner.portal_link_blocked = False
        self.learner.save()
        self.assertRedirects(self.client.post(url, data), reverse("accounts:user_list"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.user_id, account.pk)
        self.assertContains(student_session.get("/my/profile/"), self.learner.index_number)

    def test_failed_provisioning_rolls_back_family(self):
        with patch("apps.accounts.provisioning.log_action", side_effect=[None, RuntimeError("audit unavailable")]):
            with self.assertRaises(RuntimeError):
                self.family()
        self.assertEqual(User.objects.count(), 2)
        self.assertIsNone(Student.objects.get().user_id)
        self.assertIsNone(Guardian.objects.get().user_id)
