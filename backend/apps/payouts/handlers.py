"""Outbox handlers for payouts. Each checks the payout's state first, so a repeat is harmless."""

from typing import Any

from apps.common import outbox
from apps.payouts import services


@outbox.handler("payout.evaluate")
def evaluate(payload: dict[str, Any]) -> None:
    services.evaluate(payload["interview_id"])


@outbox.handler("payout.submit", atomic=False)
def submit(payload: dict[str, Any]) -> None:
    services.submit(payload["payout_id"])
