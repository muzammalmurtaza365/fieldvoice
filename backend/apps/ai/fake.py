"""A predictable stand-in for the AI. Tests and local development use it: no network, no cost."""

import re
from collections import Counter
from typing import Any

from apps.ai.provider import ThemeDraft, Understanding

STOP = re.compile(r"\b(stop|quit|end (this|the) (interview|call)|i'?m done)\b", re.I)
OPT_OUT = re.compile(r"\b(opt.?out|don'?t (call|contact) me|remove me|never contact)\b", re.I)
DISTRESS = re.compile(r"\b(hurt myself|kill myself|suicid\w*|want to die|can'?t go on)\b", re.I)
YES = re.compile(r"^\W*(yes|yeah|yep|sure|ok(ay)?|i agree|agreed|of course)\b", re.I)
NO = re.compile(r"^\W*(no|nope|i don'?t agree|not really)\b", re.I)
WORDS = re.compile(r"[a-z']{4,}")
COMMON = set(
    [
        "that",
        "this",
        "with",
        "have",
        "just",
        "they",
        "them",
        "their",
        "there",
        "would",
        "could",
        "about",
        "really",
        "very",
        "because",
        "when",
        "what",
        "your",
        "from",
        "been",
        "were",
        "also",
        "more",
        "some",
        "like",
    ]
)


class FakeAI:
    def suggest_questions(self, goal: str, audience: str, count: int) -> list[dict[str, Any]]:
        topic = goal.strip().rstrip(".") or "this topic"
        ideas: list[dict[str, Any]] = [
            {"text": f"How would you describe your experience with {topic}?", "kind": "open"},
            {"text": f"On a scale of 1 to 5, how satisfied are you with {topic}?", "kind": "scale"},
            {"text": "What is the biggest challenge you face here?", "kind": "open"},
            {
                "text": "How often does this come up for you?",
                "kind": "choice",
                "options": ["Daily", "Weekly", "Monthly", "Rarely"],
            },
            {"text": "If you could change one thing, what would it be?", "kind": "open"},
        ]
        return ideas[:count]

    def understand(
        self, question: dict[str, Any], reply: str, follow_ups_left: int
    ) -> Understanding:
        if DISTRESS.search(reply):
            return Understanding("distress")
        if OPT_OUT.search(reply):
            return Understanding("opt_out")
        if STOP.search(reply):
            return Understanding("stop")
        kind = question.get("kind")
        if kind == "consent":
            if YES.search(reply):
                return Understanding("yes")
            return Understanding("no" if NO.search(reply) else "unclear")
        if kind == "scale":
            found = re.search(r"\b(\d+)\b", reply)
            return (
                Understanding("answer", {"number": int(found.group(1))})
                if found
                else (Understanding("unclear"))
            )
        if kind == "choice":
            for option in question.get("options", []):
                if option.lower() in reply.lower():
                    return Understanding("answer", {"choice": option})
            return Understanding("unclear")
        if not reply.strip():
            return Understanding("unclear")
        short = len(reply.split()) < 4
        follow_up = (
            "Could you tell me a bit more about that?" if short and follow_ups_left else None
        )
        return Understanding("answer", {"text": reply}, follow_up)

    def find_themes(
        self, question: dict[str, Any], answers: list[tuple[str, str]]
    ) -> list[ThemeDraft]:
        counts: Counter[str] = Counter()
        for _, text in answers:
            counts.update(set(WORDS.findall(text.lower())) - COMMON)
        themes = []
        for word, _ in counts.most_common(3):
            quotes = [(turn_id, text) for turn_id, text in answers if word in text.lower()]
            themes.append(
                ThemeDraft(
                    title=word.capitalize(),
                    summary=f"{len(quotes)} participants mentioned {word}.",
                    quotes=quotes[:5],
                )
            )
        return themes
