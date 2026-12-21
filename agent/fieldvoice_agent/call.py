"""One call, from connecting to hanging up. The backend decides what is said; this only relays.

Saved as it goes: every turn reaches the backend before the next is spoken, so a dropped call or
a crashed agent loses at most the sentence being spoken, and a new call resumes the interview.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any

from fieldvoice_agent.api import AgentAPI, CallEnded, OutOfStep
from fieldvoice_agent.line import Line

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limits:
    max_call_seconds: float = 30 * 60
    max_silence_seconds: float = 20
    # A silent participant is prompted this many times, then the call ends.
    silence_prompts: int = 2


SILENCE_PROMPT = "Are you still there? Take your time."


@dataclass
class Outcome:
    reason: str
    turns_sent: int


def run_call(api: AgentAPI, line: Line, limits: Limits = Limits()) -> Outcome:
    started = time.monotonic()
    sent = 0
    try:
        session = api.session()
    except CallEnded:
        line.hang_up()
        return Outcome("already_ended", 0)
    seen = _speak_new(line, session.turns, 0)
    ended = session.ended
    silences = 0
    while not ended:
        if time.monotonic() - started > limits.max_call_seconds:
            return _finish(api, line, "max_duration", sent)
        heard = line.listen(limits.max_silence_seconds)
        if heard is None or not heard.strip():
            silences += 1
            if silences > limits.silence_prompts:
                return _finish(api, line, "silence", sent)
            line.speak(SILENCE_PROMPT)
            continue
        silences = 0
        try:
            turns, ended = api.reply(seen, heard)
        except OutOfStep as error:
            # Another connection moved on. Continue from the backend's transcript.
            seen = _speak_new(line, error.turns, seen)
            continue
        except CallEnded:
            return _finish(api, line, "participant_hung_up", sent, report=False)
        sent += 1
        seen = _speak_new(line, turns, seen)
    line.hang_up()
    return Outcome("completed", sent)


def _speak_new(line: Line, turns: list[dict[str, Any]], seen: int) -> int:
    for turn in turns:
        if turn["sequence"] > seen:
            if turn["speaker"] == "agent":
                line.speak(turn["text"])
            seen = turn["sequence"]
    return seen


def _finish(api: AgentAPI, line: Line, reason: str, sent: int, report: bool = True) -> Outcome:
    if report:
        api.hangup(reason)
    line.hang_up()
    logger.info("Call ended: %s after %s turns", reason, sent)
    return Outcome(reason, sent)
