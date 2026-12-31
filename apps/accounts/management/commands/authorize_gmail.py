"""One-time interactive authorization on the operator's local computer only."""
import json
import os
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from google_auth_oauthlib.flow import InstalledAppFlow

from apps.accounts.gmail import SCOPE, TOKEN_URL


class Command(BaseCommand):
    help = "Authorize the school Gmail sender locally and create a private .env.gmail for Render."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--client", required=True, type=Path, help="Google Desktop OAuth client JSON file")
        parser.add_argument("--sender", required=True, help="The Google mailbox to authorize")

    def handle(self, *args, **options):
        if os.environ.get("RENDER"):
            raise CommandError("Run this command on your local computer, not Render.")
        output = settings.BASE_DIR / ".env.gmail"
        if output.exists():
            raise CommandError("Move the existing .env.gmail to a safe location before reauthorizing.")
        sender = options["sender"].strip()
        try:
            validate_email(sender)
        except ValidationError:
            raise CommandError("Enter the school Gmail address.") from None
        try:
            installed = json.loads(options["client"].read_text(encoding="utf-8"))["installed"]
            client_id = installed["client_id"]
            client_secret = installed["client_secret"]
            if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise CommandError("Select a Google OAuth Desktop app client JSON download.") from None

        # Do not accept arbitrary OAuth endpoints from a downloaded file.
        flow = InstalledAppFlow.from_client_config({"installed": {
            "client_id": client_id, "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth", "token_uri": TOKEN_URL,
        }}, scopes=[SCOPE], autogenerate_code_verifier=True)
        self.stdout.write("Sign in with the specified school sender in your browser and approve sending email.")
        try:
            credentials = flow.run_local_server(
                host="127.0.0.1", port=0, timeout_seconds=300, authorization_prompt_message=None,
                access_type="offline", prompt="consent", login_hint=sender,
            )
        except Exception:
            raise CommandError("Google authorization failed or timed out. Check the client and consent settings.") from None
        granted = credentials.granted_scopes or credentials.scopes or ()
        if not credentials.refresh_token or set(granted) != {SCOPE}:
            raise CommandError("Google did not grant offline Gmail sending. Reauthorize with send access.")

        values = {
            "RECOVERY_EMAIL_PROVIDER": "gmail",
            "GMAIL_SENDER_EMAIL": sender,
            "GMAIL_CLIENT_ID": client_id,
            "GMAIL_CLIENT_SECRET": client_secret,
            "GMAIL_REFRESH_TOKEN": credentials.refresh_token,
        }
        if any(not isinstance(v, str) or any(c in v for c in "\r\n\0") for v in values.values()):
            raise CommandError("Unexpected format in Google credentials.")
        try:
            # Exclusive creation; never overwrite credentials or print tokens.
            with open(output, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
                stream.write("".join(f"{key}={value}\n" for key, value in values.items()))
        except OSError:
            raise CommandError("Could not create .env.gmail. Check the project directory permissions.") from None
        self.stdout.write(self.style.SUCCESS(
            "Created private .env.gmail. Import it into Render Environment, deploy, and test a reset. "
            "Do not share or commit this file."
        ))
