"""The backend's agent API, version 1. The agent has no database: this is all it can do.

Every call is safe to repeat. A reply is sent with `after`, the last turn the agent saw, so if
the answer is lost the same request is sent again and the backend returns the same reply.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class CallEnded(Exception):
    """The backend says this call or interview is over."""


class OutOfStep(Exception):
    """The backend has a different transcript. It is attached, to continue from."""

    def __init__(self, turns: list[dict[str, Any]]) -> None:
        super().__init__("out of step")
        self.turns = turns


@dataclass
class Session:
    turns: list[dict[str, Any]]
    ended: bool
    memory: list[dict[str, Any]]


class AgentAPI:
    def __init__(
        self,
        base_url: str,
        token: str,
        client: httpx.Client | None = None,
        attempts: int = 4,
        backoff: float = 0.5,
    ) -> None:
        self.client = client or httpx.Client(base_url=base_url, timeout=15)
        self.headers = {"Authorization": f"Bearer {token}"}
        self.attempts = attempts
        self.backoff = backoff

    def _post(self, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        for attempt in range(1, self.attempts + 1):
            try:
                response = self.client.post(path, json=body, headers=self.headers)
            except httpx.TransportError as error:
                logger.warning(
                    "Agent API %s failed (%s), attempt %s", path, type(error).__name__, attempt
                )
            else:
                if response.status_code < 500 and response.status_code != 429:
                    return response
                logger.warning(
                    "Agent API %s returned %s, attempt %s", path, response.status_code, attempt
                )
            if attempt < self.attempts:
                time.sleep(self.backoff * 2 ** (attempt - 1))
        raise ConnectionError(f"Agent API {path} is unavailable")

    def _check(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code in (401, 410):
            raise CallEnded(response.json().get("detail", ""))
        if response.status_code == 409:
            raise OutOfStep(response.json().get("turns", []))
        response.raise_for_status()
        body: dict[str, Any] = response.json()
        return body

    def session(self) -> Session:
        body = self._check(self._post("/api/agent/v1/session"))
        return Session(body["turns"], body["ended"], body.get("memory", []))

    def reply(self, after: int, text: str) -> tuple[list[dict[str, Any]], bool]:
        body = self._check(self._post("/api/agent/v1/reply", {"after": after, "text": text}))
        return body["turns"], body["ended"]

    def hangup(self, reason: str) -> None:
        try:
            self._post("/api/agent/v1/hangup", {"reason": reason})
        except ConnectionError:
            logger.warning("Could not report the hang-up; the attempt stays open until it expires")
