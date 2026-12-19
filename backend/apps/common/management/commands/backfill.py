from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.common.backfill import BACKFILLS, SourceRetired


class Command(BaseCommand):
    help = "Run a data backfill, or check that the required ones are finished."

    def add_arguments(self, parser: CommandParser) -> None:
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("name", nargs="?", choices=sorted(BACKFILLS) or None)
        group.add_argument("--check", action="store_true")
        parser.add_argument("--batch-size", type=int, default=1000)
        parser.add_argument("--pause", type=float, default=0.02)

    def handle(self, *args: Any, **options: Any) -> None:
        if options["check"]:
            unfinished = [n for n, b in BACKFILLS.items() if b.required and not b.is_finished()]
            if unfinished:
                raise CommandError("Run these backfills first: " + ", ".join(unfinished))
            self.stdout.write("Required backfills are complete.")
            return
        if options["name"] not in BACKFILLS:
            raise CommandError("Unknown backfill")
        try:
            changed = BACKFILLS[options["name"]].run(options["batch_size"], options["pause"])
        except SourceRetired as error:
            raise CommandError(str(SourceRetired.__doc__)) from error
        self.stdout.write(f"Updated {changed} rows.")
