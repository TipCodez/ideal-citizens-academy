"""Preview or backfill active learner and guardian logins in one school."""
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.provisioning import eligible_profiles, plan, provision
from apps.organisations.models import School
from apps.students.models import Guardian, Student


class Command(BaseCommand):
    help = "Preview portal links for one school; pass --apply to create and link safe matches."

    def add_arguments(self, parser):
        parser.add_argument("--school", required=True, help="Exact school code")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            school = School.objects.get(code=options["school"], is_active=True)
        except School.DoesNotExist:
            raise CommandError("No active school with that code.")
        apply = options["apply"]
        self.stdout.write(f"{'Applying' if apply else 'Dry run'}: {school.code}")
        for model in [Student, Guardian]:
            counts = Counter()
            profiles = eligible_profiles(model, school.pk).order_by("pk")
            # Keyset paging: writes remove rows from the eligible queryset.
            last = 0
            while batch := list(profiles.filter(pk__gt=last)[:100]):
                for record in batch:
                    result = provision(record) if apply else plan(record)
                    counts[result.action] += 1
                    if result.action == "review":
                        self.stdout.write(f"Review {model.__name__} #{record.pk}: {result.reason}")
                last = batch[-1].pk
            self.stdout.write(f"{model.__name__}: create={counts['create']} link={counts['link']} review={counts['review']}")
