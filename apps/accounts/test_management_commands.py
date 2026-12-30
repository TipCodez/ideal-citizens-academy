from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase


class BootstrapSuperuserTests(TestCase):
    env = {
        "DJANGO_SUPERUSER_USERNAME": "render-admin",
        "DJANGO_SUPERUSER_EMAIL": "admin@example.com",
        "DJANGO_SUPERUSER_PASSWORD": "A-strong-render-password-42",
    }

    def test_skips_when_environment_is_incomplete(self):
        output = StringIO()
        with patch.dict("os.environ", {}, clear=True):
            call_command("bootstrap_superuser", stdout=output)

        self.assertFalse(get_user_model().objects.exists())
        self.assertIn("Skipping superuser bootstrap", output.getvalue())

    def test_creates_active_superuser(self):
        with patch.dict("os.environ", self.env, clear=True):
            call_command("bootstrap_superuser")

        user = get_user_model().objects.get(username="render-admin")
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertFalse(user.is_suspended)
        self.assertEqual(user.role, "super_admin")
        self.assertTrue(user.check_password(self.env["DJANGO_SUPERUSER_PASSWORD"]))

    def test_redeployment_preserves_a_superuser_password_reset(self):
        user = get_user_model().objects.create_superuser(
            self.env["DJANGO_SUPERUSER_USERNAME"], password="Changed-after-deploy-274!",
        )
        previous = user.password
        with patch.dict("os.environ", self.env, clear=True):
            call_command("bootstrap_superuser")
        user.refresh_from_db()
        self.assertEqual(user.password, previous)

    def test_repairs_existing_user_and_password(self):
        User = get_user_model()
        user = User.objects.create_user(
            username="render-admin",
            password="old-password",
            is_active=False,
            is_staff=False,
            is_superuser=False,
            is_suspended=True,
            role="teacher",
        )

        with patch.dict("os.environ", self.env, clear=True):
            call_command("bootstrap_superuser")

        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertFalse(user.is_suspended)
        self.assertEqual(user.role, "super_admin")
        self.assertTrue(user.check_password(self.env["DJANGO_SUPERUSER_PASSWORD"]))
