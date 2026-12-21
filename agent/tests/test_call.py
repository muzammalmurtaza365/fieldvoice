import json
from typing import Any

import httpx
import pytest

from fieldvoice_agent.api import AgentAPI, OutOfStep
from fieldvoice_agent.call import Limits, run_call
from fieldvoice_agent.line import ScriptedLine

QUESTIONS = [
    "Do you agree to take part?",
    "How do you get to work?",
    "How happy are you with it? Please answer with a number from 1 to 5.",
    "How often do you work from home? The options are: Never, Sometimes, Often.",
    "Is there anything else you'd like to add?",
]


class Backend:
    """Follows the real API's rules: replies are keyed by `after`, and a resend is answered
    with the reply already given."""

    def __init__(self, *, lose_first_reply: bool = False, fail_first: int = 0) -> None:
        self.turns: list[dict[str, Any]] = [
            {"sequence": 1, "speaker": "agent", "text": QUESTIONS[0]}
        ]
        self.asked = 1
        self.ended = False
        self.lose_first_reply = lose_first_reply
        self.fail_first = fail_first
        self.hangups: list[str] = []
        self.requests = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.fail_first:
            self.fail_first -= 1
            return httpx.Response(503)
        if request.headers["Authorization"] != "Bearer token":
            return httpx.Response(401, json={"detail": "unknown"})
        path = request.url.path
        if path.endswith("/session"):
            return httpx.Response(
                200, json={"turns": self.turns, "ended": self.ended, "memory": []}
            )
        if path.endswith("/hangup"):
            self.hangups.append(json.loads(request.content)["reason"])
            return httpx.Response(204)
        body = json.loads(request.content)
        after, text = body["after"], body["text"]
        existing = [t for t in self.turns if t["sequence"] == after + 1]
        if existing:
            if existing[0]["text"] != text:
                return httpx.Response(409, json={"turns": self.turns})
            return httpx.Response(
                200,
                json={
                    "turns": [t for t in self.turns if t["sequence"] > after + 1],
                    "ended": self.ended,
                },
            )
        if after != self.turns[-1]["sequence"]:
            return httpx.Response(409, json={"turns": self.turns})
        self.turns.append({"sequence": after + 1, "speaker": "participant", "text": text})
        if self.asked < len(QUESTIONS):
            reply = QUESTIONS[self.asked]
            self.asked += 1
        else:
            reply, self.ended = "Thank you. Goodbye.", True
        new = {"sequence": after + 2, "speaker": "agent", "text": reply}
        self.turns.append(new)
        if self.lose_first_reply:
            self.lose_first_reply = False
            raise httpx.ReadTimeout("answer lost", request=request)
        return httpx.Response(200, json={"turns": [new], "ended": self.ended})


def api(backend: Backend) -> AgentAPI:
    client = httpx.Client(base_url="http://api", transport=httpx.MockTransport(backend.handle))
    return AgentAPI("http://api", "token", client=client, backoff=0)


def participant_turns(backend: Backend) -> list[str]:
    return [t["text"] for t in backend.turns if t["speaker"] == "participant"]


def test_a_cooperative_call_completes() -> None:
    backend = Backend()
    line = ScriptedLine()
    outcome = run_call(api(backend), line)
    assert outcome.reason == "completed"
    assert backend.ended
    assert line.hung_up
    assert participant_turns(backend)[2:4] == ["4", "Never"]
    assert line.heard[-1] == "Thank you. Goodbye."


def test_a_lost_answer_is_resent_once_and_not_duplicated() -> None:
    backend = Backend(lose_first_reply=True)
    line = ScriptedLine()
    assert run_call(api(backend), line).reason == "completed"
    assert participant_turns(backend)[0] == "Yes, that's fine."
    assert len(participant_turns(backend)) == len(QUESTIONS)
    # The agent still heard the second question exactly once.
    assert line.heard.count(QUESTIONS[1]) == 1


def test_a_backend_restart_is_retried() -> None:
    backend = Backend(fail_first=2)
    assert run_call(api(backend), ScriptedLine()).reason == "completed"


def test_silence_ends_the_call_politely() -> None:
    backend = Backend()
    line = ScriptedLine("silent")
    outcome = run_call(api(backend), line, Limits(silence_prompts=2))
    assert outcome.reason == "silence"
    assert backend.hangups == ["silence"]
    assert line.heard.count("Are you still there? Take your time.") == 2
    assert not backend.ended  # the interview stays open, so a later call can resume it


def test_the_call_length_is_capped() -> None:
    backend = Backend()
    outcome = run_call(api(backend), ScriptedLine(), Limits(max_call_seconds=-1))
    assert outcome.reason == "max_duration"
    assert backend.hangups == ["max_duration"]


def test_an_ended_call_is_not_continued() -> None:
    backend = Backend()
    backend.ended = True
    assert run_call(api(backend), ScriptedLine()).reason == "completed"
    assert participant_turns(backend) == []


def test_a_forged_token_gets_nothing() -> None:
    backend = Backend()
    client = httpx.Client(base_url="http://api", transport=httpx.MockTransport(backend.handle))
    outcome = run_call(AgentAPI("http://api", "forged", client=client, backoff=0), ScriptedLine())
    assert outcome.reason == "already_ended"


def test_an_out_of_step_agent_continues_from_the_backend() -> None:
    backend = Backend()
    # Another connection already answered the consent question.
    backend.turns += [
        {"sequence": 2, "speaker": "participant", "text": "yes"},
        {"sequence": 3, "speaker": "agent", "text": QUESTIONS[1]},
    ]
    backend.asked = 2
    agent = api(backend)
    with pytest.raises(OutOfStep):
        agent.reply(1, "different")
    assert run_call(agent, ScriptedLine()).reason == "completed"
