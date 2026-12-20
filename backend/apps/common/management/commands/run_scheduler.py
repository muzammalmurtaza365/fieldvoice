import signal
from typing import Any

from django.core.management.base import BaseCommand

from apps.common.scheduler import run_forever


class Command(BaseCommand):
    help = "Run periodic jobs. Safe to run in both slots: only one is active at a time."

    def handle(self, *args: Any, **options: Any) -> None:
        stopping = False

        def stop(*_: Any) -> None:
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        run_forever(lambda: stopping)
