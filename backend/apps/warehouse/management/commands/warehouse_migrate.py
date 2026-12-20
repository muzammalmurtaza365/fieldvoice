from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.warehouse import migrations
from apps.warehouse.client import get_warehouse


class Command(BaseCommand):
    help = "Check or apply the BigQuery migrations."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--check", action="store_true", help="only check the files")

    def handle(self, *args: Any, **options: Any) -> None:
        found = migrations.load()
        if errors := migrations.all_problems(found):
            raise CommandError("Unsafe warehouse migrations:\n" + "\n".join(errors))
        if options["check"]:
            self.stdout.write(f"{len(found)} warehouse migrations are safe.")
            return
        warehouse = get_warehouse()
        if warehouse is None:
            self.stdout.write("No warehouse is configured. Skipped.")
            return
        applied = migrations.apply(warehouse, found)
        self.stdout.write(f"Applied: {', '.join(applied) or 'nothing new'}")
