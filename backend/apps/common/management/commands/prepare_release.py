from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import OperationalError
from psycopg import errors

BUSY = 75


class Command(BaseCommand):
    """One command, so a deploy starts one container instead of three."""

    help = "Check this release against the live one (its migrations on stdin), then migrate."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--first", action="store_true", help="there is no live release yet")

    def handle(self, *args: Any, **options: Any) -> None:
        if not options["first"]:
            call_command("release_check")
        try:
            call_command("migrate", interactive=False, stdout=self.stdout)
        except OperationalError as error:
            busy = (errors.LockNotAvailable, errors.QueryCanceled, errors.DeadlockDetected)
            if isinstance(error.__cause__, busy):
                raise CommandError("The table is busy.", returncode=BUSY) from error
            raise
        call_command("backfill", check=True, stdout=self.stdout)
