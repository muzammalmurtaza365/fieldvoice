"""The payout provider behind an interface. The provider collects bank details, never us."""

import json
import time
from dataclasses import dataclass
from typing import Protocol

import redis
from django.conf import settings


class PayoutRejected(Exception):
    """The provider refused it, for example an invalid recipient. Nothing was sent."""


class ProviderUnavailable(Exception):
    """No answer. The payout may or may not exist: look it up by reference, never resend."""


@dataclass(frozen=True)
class ProviderPayout:
    provider_id: str
    reference: str
    amount_minor: int
    currency: str
    status: str  # "submitted", "paid" or "failed"


class PayoutProvider(Protocol):
    name: str

    def send(
        self, reference: str, amount_minor: int, currency: str, recipient: str
    ) -> ProviderPayout:
        """Idempotent by reference: sending the same reference again returns the first payout."""

    def lookup(self, reference: str) -> ProviderPayout | None: ...

    def list_recent(self) -> list[ProviderPayout]: ...


class FakePayoutProvider:
    """Moves no money. Keeps payouts in Redis; each is "paid" a few seconds after it is sent.

    `fail` makes the next sends fail: "reject", "timeout" (sent, but the answer is lost) or
    "down" (not sent). Tests also use `tamper` to fake a mismatch with our records.
    """

    name = "fake"
    KEY = "fakepayouts:payouts"
    PAID_AFTER_SECONDS = 5
    fail: str = ""

    def _redis(self) -> redis.Redis:
        return redis.Redis.from_url(settings.REDIS_URL)

    def _read(self, raw: bytes | str) -> ProviderPayout:
        data = json.loads(raw)
        status = data["status"]
        if status == "submitted" and time.time() - data["at"] >= self.PAID_AFTER_SECONDS:
            status = "paid"
        return ProviderPayout(
            data["id"], data["reference"], data["amount_minor"], data["currency"], status
        )

    def send(
        self, reference: str, amount_minor: int, currency: str, recipient: str
    ) -> ProviderPayout:
        if self.fail == "reject":
            raise PayoutRejected
        if self.fail == "down":
            raise ProviderUnavailable
        record = {
            "id": f"fakepay_{reference}",
            "reference": reference,
            "amount_minor": amount_minor,
            "currency": currency,
            "status": "submitted",
            "at": time.time(),
        }
        client = self._redis()
        client.hsetnx(self.KEY, reference, json.dumps(record))
        if self.fail == "timeout":
            raise ProviderUnavailable
        stored = client.hget(self.KEY, reference)
        if stored is None:
            raise ProviderUnavailable
        return self._read(stored)

    def lookup(self, reference: str) -> ProviderPayout | None:
        raw = self._redis().hget(self.KEY, reference)
        return self._read(raw) if raw else None

    def list_recent(self) -> list[ProviderPayout]:
        return [self._read(raw) for raw in self._redis().hvals(self.KEY)]

    def tamper(self, reference: str, **changes: object) -> None:
        client = self._redis()
        data = json.loads(client.hget(self.KEY, reference) or "{}")
        client.hset(self.KEY, reference, json.dumps({**data, **changes}))


_fake = FakePayoutProvider()


def get_provider() -> PayoutProvider:
    return _fake
