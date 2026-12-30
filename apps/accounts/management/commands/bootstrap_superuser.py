"""Create or repair the initial production superuser from environment variables."""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create or update the bootstrap superuser when all required environment variables are set."

    def handle(self, *args, **options):
        username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip()
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")

        if not all((username, email, password)):
            self.stdout.write(
                "Skipping superuser bootstrap: set DJANGO_SUPERUSER_USERNAME, "
                "DJANGO_SUPERUSER_EMAIL, and DJANGO_SUPERUSER_PASSWORD to enable it."
            )
            return

        User = get_user_model()
        user, created = User.objects.get_or_create(username=username, defaults={"email": email})
        if not created and user.role in {"student", "parent"}:
            raise CommandError("Bootstrap username belongs to a portal user. Choose a different username.")
        if not created and user.is_superuser and user.has_usable_password():
            self.stdout.write("Existing superuser preserved. Skipping bootstrap.")
            return
        user.email = email
        user.is_active = True
        user.is_staff = True
        user.is_superuser = True
        if hasattr(user, "is_suspended"):
            user.is_suspended = False
        if hasattr(user, "role"):
            user.role = "super_admin"
        user.set_password(password)
        user.save()

        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} bootstrap superuser '{username}'."))
