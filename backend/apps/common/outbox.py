"""Background jobs that are never lost and never half done.

    enqueue("study.published", {"study_id": str(study.id)})   inside the transaction

The message commits with the change. The scheduler sends it to a worker, which runs the handler
and marks it done. A message sent but not done in time is sent again, so handlers must be safe to
run twice. Workers run one generic Celery task, so a worker from an older release never meets a
task name it does not know; it leaves unknown topics for the release that has them.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.common.models import OutboxMessage

logger = logging.getLogger(__name__)
Status = OutboxMessage.Status

MAX_ATTEMPTS = 8
# Longer than the Celery time limit, so a job that is still running is not sent twice.
REDELIVER_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class Handler:
    function: Callable[[dict[str, Any]], None]
    # False for handlers that call other services: those must check their own state first.
    atomic: bool


HANDLERS: dict[str, Handler] = {}


def handler(topic: str, *, atomic: bool = True) -> Callable[..., Any]:
    def register(function: Callable[[dict[str, Any]], None]) -> Callable[..., Any]:
        HANDLERS[topic] = Handler(function, atomic)
        return function

    return register


def enqueue(
    topic: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    delay: timedelta | None = None,
) -> None:
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("enqueue() must run inside the transaction that makes the change")
    if topic not in HANDLERS:
        raise ValueError(f"No handler for topic {topic}")
    fields: dict[str, Any] = {"topic": topic, "payload": payload}
    if delay is not None:
        fields["available_at"] = timezone.now() + delay
    if dedupe_key is not None:
        try:
            with transaction.atomic():
                OutboxMessage.objects.create(**fields, dedupe_key=dedupe_key)
        except IntegrityError:
            return
    else:
        OutboxMessage.objects.create(**fields)
    if delay is None:
        transaction.on_commit(lambda: _wake_dispatcher())


def _wake_dispatcher() -> None:
    """Send soon instead of waiting for the scheduler's next round. Failure is harmless."""
    try:
        dispatch_pending(limit=20)
    except Exception:
        logger.warning("Immediate dispatch failed; the scheduler will retry", exc_info=True)


def dispatch_pending(limit: int = 200) -> int:
    from apps.common.tasks import run_outbox_message

    now = timezone.now()
    with transaction.atomic():
        due = list(
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(topic__in=list(HANDLERS))
            .filter(
                Q(status=Status.PENDING, available_at__lte=now)
                | Q(status=Status.SENT, sent_at__lt=now - REDELIVER_AFTER)
            )
            .order_by("available_at")
            .values_list("id", flat=True)[:limit]
        )
        OutboxMessage.objects.filter(id__in=due).update(status=Status.SENT, sent_at=now)
    for message_id in due:
        # If this fails, the message stays "sent" and is sent again after REDELIVER_AFTER.
        run_outbox_message.delay(str(message_id))
    return len(due)


def run(message_id: str) -> None:
    with transaction.atomic():
        message = (
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(id=message_id, status__in=[Status.PENDING, Status.SENT])
            .first()
        )
        if message is None:
            return  # done already, or another worker has it
        found = HANDLERS.get(message.topic)
        if found is None:
            # An older release's worker. Hand it back for the release that knows the topic.
            OutboxMessage.objects.filter(id=message.id).update(status=Status.PENDING)
            return
        if not found.atomic:
            OutboxMessage.objects.filter(id=message.id).update(attempts=F("attempts") + 1)
    try:
        if found.atomic:
            with transaction.atomic():
                OutboxMessage.objects.select_for_update().filter(id=message.id).update(
                    attempts=F("attempts") + 1
                )
                found.function(message.payload)
                _mark_done(message.id)
        else:
            found.function(message.payload)
            _mark_done(message.id)
    except Exception as error:
        _record_failure(message.id, error)
        raise


def _mark_done(message_id: Any) -> None:
    OutboxMessage.objects.filter(id=message_id).update(status=Status.DONE, done_at=timezone.now())


def _record_failure(message_id: Any, error: Exception) -> None:
    message = OutboxMessage.objects.get(id=message_id)
    attempts = message.attempts + (0 if HANDLERS[message.topic].atomic is False else 1)
    failed = attempts >= MAX_ATTEMPTS
    # Only the error type: messages can contain personal data.
    OutboxMessage.objects.filter(id=message_id).update(
        attempts=attempts,
        status=Status.FAILED if failed else Status.PENDING,
        available_at=timezone.now() + timedelta(seconds=min(2**attempts, 3600)),
        last_error=type(error).__name__,
    )
    log = logger.error if failed else logger.warning
    log("Outbox message %s (%s) failed: %s", message_id, message.topic, type(error).__name__)
