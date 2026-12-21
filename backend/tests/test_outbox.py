from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from django.db import transaction
from django.utils import timezone

from apps.common import outbox
from apps.common.models import OutboxMessage
from apps.common.scheduler import holds_lock

pytestmark = pytest.mark.django_db
calls: list[str] = []


@outbox.handler("test.record")
def record(payload: dict[str, str]) -> None:
    calls.append(payload["value"])
    if payload["value"] == "explode":
        raise ValueError("handler failed")


@pytest.fixture(autouse=True)
def no_celery():  # type: ignore[no-untyped-def]
    calls.clear()
    with patch("apps.common.tasks.run_outbox_message.delay") as delay:
        yield delay


def enqueue(value: str, **kwargs: Any) -> OutboxMessage:
    with transaction.atomic():
        outbox.enqueue("test.record", {"value": value}, **kwargs)
    return OutboxMessage.objects.latest("created_at")


@pytest.mark.django_db(transaction=True)
def test_enqueue_outside_a_transaction_is_refused() -> None:
    with pytest.raises(RuntimeError):
        outbox.enqueue("test.record", {"value": "x"})


def test_a_rolled_back_change_sends_nothing() -> None:
    with transaction.atomic():
        outbox.enqueue("test.record", {"value": "x"})
        transaction.set_rollback(True)
    assert OutboxMessage.objects.count() == 0


def test_dispatch_then_run_once_even_if_delivered_twice(no_celery) -> None:  # type: ignore[no-untyped-def]
    message = enqueue("hello")
    outbox.dispatch_pending()
    no_celery.assert_called_with(str(message.id))
    outbox.run(str(message.id))
    outbox.run(str(message.id))
    assert calls == ["hello"]
    assert OutboxMessage.objects.get().status == "done"


def test_dedupe_key_creates_one_message() -> None:
    enqueue("a", dedupe_key="same")
    enqueue("a", dedupe_key="same")
    assert OutboxMessage.objects.count() == 1


def test_failure_is_retried_later_without_the_error_text() -> None:
    message = enqueue("explode")
    with pytest.raises(ValueError, match="handler failed"):
        outbox.run(str(message.id))
    message.refresh_from_db()
    assert (message.status, message.attempts, message.last_error) == ("pending", 1, "ValueError")
    assert message.available_at > timezone.now()


def test_a_lost_message_is_sent_again(no_celery) -> None:  # type: ignore[no-untyped-def]
    message = enqueue("lost")
    outbox.dispatch_pending()
    assert outbox.dispatch_pending() == 0
    OutboxMessage.objects.update(sent_at=timezone.now() - timedelta(minutes=11))
    assert outbox.dispatch_pending() == 1
    assert no_celery.call_count >= 2
    outbox.run(str(message.id))
    assert calls == ["lost"]


def test_an_older_worker_hands_back_a_topic_it_does_not_know() -> None:
    message = enqueue("later")
    with patch.dict(outbox.HANDLERS, clear=True):
        outbox.run(str(message.id))
        assert outbox.dispatch_pending() == 0
    assert OutboxMessage.objects.get().status == "pending"
    assert calls == []


def test_only_one_scheduler_holds_the_lock() -> None:
    assert holds_lock()
    assert holds_lock()
