"""Outbox handlers for interview events."""

from typing import Any

from apps.common import outbox


@outbox.handler("interview.completed")
def interview_completed(payload: dict[str, Any]) -> None:
    """Fan out to separate jobs, so a warehouse outage never delays a payout and vice versa."""
    interview_id = payload["interview_id"]
    for topic in ("warehouse.export_interview", "memory.extract", "payout.evaluate"):
        outbox.enqueue(topic, {"interview_id": interview_id}, dedupe_key=f"{topic}:{interview_id}")


@outbox.handler("memory.extract")
def memory_extract(payload: dict[str, Any]) -> None:
    from apps.participants.memory import extract

    extract(payload["interview_id"])
