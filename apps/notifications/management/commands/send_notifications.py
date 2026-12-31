from django.core.management.base import BaseCommand

from apps.notifications.worker import drain


class Command(BaseCommand):
    help = "Send pending school emails. Check the provider before explicitly retrying failed sends."

    def add_arguments(self, parser):
        parser.add_argument("--retry-failed", action="store_true")
        parser.add_argument("--school-id", type=int)

    def handle(self, **options):
        counts = drain(retry_failed=options["retry_failed"], school_id=options["school_id"])
        self.stdout.write(f"Sent: {counts.get('sent', 0)}, skipped: {counts.get('skipped', 0)}, "
                          f"failed: {counts.get('failed', 0)}")
