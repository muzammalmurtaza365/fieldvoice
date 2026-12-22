"""The single scheduler. Both slots run one; a PostgreSQL lock lets only one of them work."""

import logging
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from django.db import connection
from django.utils import timezone

from apps.common import outbox
from apps.common.models import IdempotencyKey, OutboxMessage

logger = logging.getLogger(__name__)
LOCK_KEY = 7_201_001
# Touched every round. The container health check reads its age.
HEARTBEAT = Path("/tmp/scheduler-heartbeat")  # noqa: S108


def clean_up() -> None:
    now = timezone.now()
    IdempotencyKey.objects.filter(created_at__lt=now - timedelta(days=1)).delete()
    OutboxMessage.objects.filter(
        status=OutboxMessage.Status.DONE, done_at__lt=now - timedelta(days=7)
    ).delete()


def _jobs() -> list[tuple[int, Callable[[], object]]]:
    from apps.interviews.calls import end_abandoned, reconcile_dialing
    from apps.lifecycle.services import apply_retention
    from apps.participants.memory import forget_expired
    from apps.payouts import services as payouts
    from apps.warehouse import sync

    return [
        (1, outbox.dispatch_pending),
        (30, payouts.sync),
        (60, payouts.release_held),
        (60, reconcile_dialing),
        (60, end_abandoned),
        (3600, clean_up),
        (3600, payouts.reconcile),
        (6 * 3600, sync.reconcile),
        (6 * 3600, apply_retention),
        (6 * 3600, forget_expired),
    ]


# (seconds between runs, job). Jobs must be safe if a run is skipped or repeated.
JOBS: list[tuple[int, Callable[[], object]]] = []


def holds_lock() -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) > 0 FROM pg_locks WHERE locktype = 'advisory' "
            "AND objid = %s AND pid = pg_backend_pid() AND granted",
            [LOCK_KEY],
        )
        row = cursor.fetchone()
        if row and row[0]:
            return True
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_KEY])
        row = cursor.fetchone()
        return bool(row and row[0])


def run_forever(stop: Callable[[], bool] = lambda: False) -> None:
    if not JOBS:
        JOBS.extend(_jobs())
    last_run = dict.fromkeys(range(len(JOBS)), 0.0)
    leading = False
    while not stop():
        try:
            if holds_lock():
                if not leading:
                    logger.info("This scheduler is now active")
                leading = True
                for index, (every, job) in enumerate(JOBS):
                    if time.monotonic() - last_run[index] >= every:
                        last_run[index] = time.monotonic()
                        try:
                            job()
                        except Exception:
                            # One failing job must not stop the others, outbox dispatch above all.
                            logger.exception("Scheduled job %s failed", job.__name__)
            else:
                leading = False
        except Exception:
            logger.exception("Scheduler round failed")
            leading = False
            # The session lock dies with the connection, so start again from a fresh one.
            connection.close()
        HEARTBEAT.touch()
        time.sleep(1)
