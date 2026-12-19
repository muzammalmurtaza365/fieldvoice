import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.common.release_safety import (
    OtherReleaseIsNewer,
    incompatibilities,
    release_migrations,
)


class Command(BaseCommand):
    help = "Compare this release with another one, so both can share one database."
    requires_system_checks = ()

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--list", action="store_true", help="print this release's migrations")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["list"]:
            self.stdout.write("\n".join(sorted(release_migrations())))
            return
        other = set(sys.stdin.read().split())
        if not other:
            raise CommandError("No migrations were given for the other release")
        try:
            problems = incompatibilities(other)
        except OtherReleaseIsNewer as error:
            raise CommandError(
                f"The other release is newer. It has: {error}", returncode=3
            ) from error
        if problems:
            raise CommandError("The other release cannot run:\n" + "\n".join(problems))
