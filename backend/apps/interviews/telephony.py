"""Phone calls behind an interface. The fake places no call: it hands the job to the local agent.

A real provider (SIP through LiveKit) implements the same four methods. Room names are fixed
per attempt, so after a crash we can ask the provider whether the call exists.
"""

import json
from dataclasses import dataclass
from typing import Protocol

import redis
from django.conf import settings

AGENT_QUEUE = "agent:jobs"


class CallRejected(Exception):
    """The provider refused the call. Nothing was placed."""


class ProviderUnavailable(Exception):
    """No answer from the provider. The call may or may not exist: look it up, never redial."""


@dataclass(frozen=True)
class PlacedCall:
    provider_call_id: str


class TelephonyProvider(Protocol):
    def place_call(self, room: str, to_number: str, agent_token: str) -> PlacedCall: ...

    def find(self, room: str) -> PlacedCall | None: ...

    def forget(self, rooms: list[str]) -> None:
        """Delete what the provider holds about these calls (numbers, recordings)."""

    def count(self, rooms: list[str]) -> int: ...


class FakeTelephony:
    """Keeps calls in Redis and queues them for the agent service, which answers with a
    scripted participant. Set `fail` to "reject" or "timeout" in tests."""

    KEY = "faketelephony:calls"
    fail: str = ""

    def _redis(self) -> redis.Redis:
        return redis.Redis.from_url(settings.REDIS_URL)

    def place_call(self, room: str, to_number: str, agent_token: str) -> PlacedCall:
        if self.fail == "reject":
            raise CallRejected
        client = self._redis()
        call = PlacedCall(f"fake-{room}")
        # HSETNX: placing the same room twice is one call, as with a real provider's room name.
        if client.hsetnx(
            self.KEY, room, json.dumps({"id": call.provider_call_id, "to": to_number})
        ):
            client.lpush(AGENT_QUEUE, json.dumps({"room": room, "token": agent_token}))
        if self.fail == "timeout":
            raise ProviderUnavailable  # placed, but the answer was lost
        return call

    def find(self, room: str) -> PlacedCall | None:
        raw = self._redis().hget(self.KEY, room)
        return PlacedCall(json.loads(raw)["id"]) if raw else None

    def forget(self, rooms: list[str]) -> None:
        if rooms:
            self._redis().hdel(self.KEY, *rooms)

    def count(self, rooms: list[str]) -> int:
        client = self._redis()
        return sum(1 for room in rooms if client.hexists(self.KEY, room))


_fake = FakeTelephony()


def get_provider() -> TelephonyProvider:
    return _fake
