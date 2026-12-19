from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.common.release_safety import all_migration_errors


class Command(BaseCommand):
    help = "Fail if a migration could break the release that is already running."
    requires_system_checks = ()

    def handle(self, *args: Any, **options: Any) -> None:
        if errors := all_migration_errors():
            raise CommandError("Unsafe migrations:\n" + "\n".join(errors))
        self.stdout.write("All migrations are safe for the previous release.")
