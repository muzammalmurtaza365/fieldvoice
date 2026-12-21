from typing import Any

from django.core.management.base import BaseCommand

from apps.lifecycle.services import replay


class Command(BaseCommand):
    help = "Run after restoring a backup: delete again everyone in the deletion log."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(f"Started deletion again for {replay()} restored participants.")
