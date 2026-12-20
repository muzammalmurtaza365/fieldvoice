"""Outbox handlers for interview events. Payouts (phase 4) subscribe here too."""

from typing import Any

from apps.common import outbox


@outbox.handler("interview.completed")
def interview_completed(payload: dict[str, Any]) -> None:
    """Nothing to do yet. Registered so the event is accepted and recorded."""
