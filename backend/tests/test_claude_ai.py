"""The Claude adapter, with the SDK replaced by stubs: no network, no cost."""

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from apps.ai import claude
from apps.ai.provider import AIUnavailable, checked
from tests.test_settings import start_with

OPEN = {"id": "q1", "text": "What slows you down?", "kind": "open"}


class Stub:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_ai(settings: Any, result: Any) -> tuple[claude.ClaudeAI, Stub]:
    settings.ANTHROPIC_API_KEY = "test-key"
    ai = claude.ClaudeAI()
    stub = Stub(result)
    ai.live = SimpleNamespace(messages=stub)  # type: ignore[assignment]
    ai.deep = SimpleNamespace(beta=SimpleNamespace(messages=stub))  # type: ignore[assignment]
    return ai, stub


def reply(parsed: Any, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason)


def test_an_answer_is_extracted_and_then_checked(settings: Any) -> None:
    parsed = claude._Understanding(
        intent="answer", answer=claude._Answer(text="  Slow builds  "), follow_up="Which ones?"
    )
    ai, stub = make_ai(settings, reply(parsed))
    result = checked(ai.understand(OPEN, "slow builds", 1), OPEN, 1)
    assert result.value == {"text": "Slow builds"}
    assert result.follow_up == "Which ones?"
    call = stub.calls[0]
    assert call["model"] == claude.LIVE_MODEL
    # The participant's words go in as quoted data inside JSON, not as instructions.
    assert '"participant_reply": "slow builds"' in call["messages"][0]["content"]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_an_incomplete_reply_asks_again_instead_of_guessing(
    settings: Any, stop_reason: str
) -> None:
    ai, _ = make_ai(settings, reply(None, stop_reason))
    assert ai.understand(OPEN, "anything", 1).intent == "unclear"


def test_a_timeout_pauses_the_interview(settings: Any) -> None:
    error = anthropic.APITimeoutError(request=httpx2.Request("POST", "https://example.invalid"))
    ai, _ = make_ai(settings, error)
    with pytest.raises(AIUnavailable):
        ai.understand(OPEN, "anything", 1)


def test_a_server_error_is_reported_as_unavailable(settings: Any) -> None:
    request = httpx2.Request("POST", "https://example.invalid")
    error = anthropic.InternalServerError(
        "boom", response=httpx2.Response(500, request=request), body=None
    )
    ai, _ = make_ai(settings, error)
    with pytest.raises(AIUnavailable):
        ai.suggest_questions("goal", "audience", 3)


def test_themes_use_the_deep_model_with_fallbacks(settings: Any) -> None:
    parsed = claude._Themes(
        themes=[
            claude._Theme(
                title="Speed",
                summary="Builds are slow.",
                quotes=[claude._Quote(answer_id="t1", quote="slow builds")],
            )
        ]
    )
    ai, stub = make_ai(settings, reply(parsed))
    drafts = ai.find_themes(OPEN, [("t1", "slow builds every day")])
    assert drafts[0].quotes == [("t1", "slow builds")]
    call = stub.calls[0]
    assert call["model"] == claude.DEEP_MODEL
    assert call["fallbacks"] == "default"
    assert call["betas"] == [claude.FALLBACK_BETA]


def test_refused_themes_are_retried_later(settings: Any) -> None:
    ai, _ = make_ai(settings, reply(None, "refusal"))
    with pytest.raises(AIUnavailable):
        ai.find_themes(OPEN, [("t1", "text")])


def test_suggestions_are_capped_at_the_count(settings: Any) -> None:
    questions = [claude._Question(text=f"Question {i}?", kind="open") for i in range(6)]
    ai, _ = make_ai(settings, reply(claude._Questions(questions=questions)))
    assert len(ai.suggest_questions("goal", "audience", 3)) == 3


def test_claude_without_a_key_stops_startup() -> None:
    result = start_with(AI_PROVIDER="claude", ANTHROPIC_API_KEY="")
    assert result.returncode != 0
    assert "ANTHROPIC_API_KEY must be set" in result.stderr


def test_an_unknown_provider_stops_startup() -> None:
    result = start_with(AI_PROVIDER="openai")
    assert result.returncode != 0
    assert "AI_PROVIDER must be" in result.stderr
