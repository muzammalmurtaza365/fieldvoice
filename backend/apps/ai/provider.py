"""The AI behind an interface. Everything it returns is checked before use.

The AI phrases nothing that the code has not approved: it classifies replies, extracts answers,
proposes follow-up questions and groups answers into themes. Participant speech is untrusted
input, and the AI has no tool that can reach any data.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Intent = Literal["answer", "yes", "no", "stop", "opt_out", "distress", "unclear"]
INTENTS: set[str] = {"answer", "yes", "no", "stop", "opt_out", "distress", "unclear"}


@dataclass(frozen=True)
class Understanding:
    intent: Intent
    value: dict[str, Any] | None = None
    follow_up: str | None = None


@dataclass(frozen=True)
class ThemeDraft:
    title: str
    summary: str
    # (turn id, exact quote from that turn)
    quotes: list[tuple[str, str]] = field(default_factory=list)


class AIProvider(Protocol):
    def suggest_questions(self, goal: str, audience: str, count: int) -> list[dict[str, Any]]: ...

    def understand(
        self, question: dict[str, Any], reply: str, follow_ups_left: int
    ) -> Understanding: ...

    def find_themes(
        self, question: dict[str, Any], answers: list[tuple[str, str]]
    ) -> list[ThemeDraft]: ...


class AIUnavailable(Exception):
    """The provider failed or timed out. The interview pauses instead of guessing."""


QUESTION_KINDS = ("open", "scale", "choice")


def clean_question(raw: Any) -> dict[str, Any] | None:
    """A question from the AI or a user, or None if it is not usable."""
    if not isinstance(raw, dict):
        return None
    text = str(raw.get("text", "")).strip()
    kind = raw.get("kind", "open")
    if not 3 <= len(text) <= 500 or kind not in QUESTION_KINDS:
        return None
    question: dict[str, Any] = {"text": text, "kind": kind}
    if kind == "choice":
        options = [str(o).strip()[:100] for o in raw.get("options") or [] if str(o).strip()]
        if not 2 <= len(options) <= 10:
            return None
        question["options"] = options
    return question


def checked(understanding: Any, question: dict[str, Any], follow_ups_left: int) -> Understanding:
    """Reject anything outside the schema, so a manipulated reply cannot steer the interview."""
    if not isinstance(understanding, Understanding) or understanding.intent not in INTENTS:
        return Understanding("unclear")
    if understanding.intent != "answer":
        return Understanding(understanding.intent)
    value = understanding.value or {}
    kind = question.get("kind", "open")
    if kind == "scale":
        number = value.get("number")
        low, high = question.get("min", 1), question.get("max", 5)
        if not isinstance(number, int) or isinstance(number, bool) or not low <= number <= high:
            return Understanding("unclear")
        value = {"number": number}
    elif kind == "choice":
        if value.get("choice") not in question.get("options", []):
            return Understanding("unclear")
        value = {"choice": value["choice"]}
    else:
        text = value.get("text")
        if not isinstance(text, str) or not text.strip():
            return Understanding("unclear")
        value = {"text": text.strip()[:5000]}
    follow_up = understanding.follow_up if follow_ups_left > 0 else None
    if follow_up is not None:
        follow_up = re.sub(r"\s+", " ", str(follow_up)).strip()[:300]
        if not follow_up.endswith("?"):
            follow_up = None
    return Understanding("answer", value, follow_up or None)


def checked_themes(drafts: Any, turns: dict[str, str], limit: int = 8) -> list[ThemeDraft]:
    """Keep only quotes that appear word for word in the turn they cite."""
    result = []
    for draft in drafts if isinstance(drafts, list) else []:
        if not isinstance(draft, ThemeDraft):
            continue
        quotes = [
            (turn_id, quote.strip())
            for turn_id, quote in draft.quotes
            if turn_id in turns and quote.strip() and quote.strip() in turns[turn_id]
        ]
        unique = list(dict.fromkeys(quotes))
        if unique and draft.title.strip():
            result.append(
                ThemeDraft(draft.title.strip()[:200], draft.summary.strip()[:2000], unique)
            )
    return result[:limit]
