from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.payouts.models import ReconciliationRun


class Command(BaseCommand):
    help = "After a person has checked a reconciliation mismatch: let payouts start again."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("run_id")

    def handle(self, *args: Any, **options: Any) -> None:
        changed = ReconciliationRun.objects.filter(
            id=options["run_id"], resolved_at__isnull=True
        ).update(resolved_at=timezone.now())
        if not changed:
            raise CommandError("No unresolved run with that id")
        self.stdout.write("Resolved. Held payouts are released on the next scheduler round.")
