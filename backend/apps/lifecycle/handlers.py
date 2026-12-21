"""Outbox handlers for deletion. Each one checks state first, so a repeat does no harm."""

from typing import Any

from apps.common import outbox
from apps.lifecycle import services


@outbox.handler("deletion.run", atomic=False)
def run(payload: dict[str, Any]) -> None:
    services.run(payload["request_id"])


@outbox.handler("deletion.verify", atomic=False)
def verify(payload: dict[str, Any]) -> None:
    services.verify(payload["request_id"])
