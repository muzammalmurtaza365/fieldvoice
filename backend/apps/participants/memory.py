"""Cross-call memory: what a participant told us, kept for their next interview.

Stored only when the study turned memory on and the participant consented. Never crosses
organizations, expires, and links to its source turn. Read back as untrusted input.
"""

from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.common.crypto import decrypt, encrypt
from apps.interviews.models import Answer, Consent, Interview, Turn
from apps.participants.models import MemoryFact, Participant

KEEP_FOR = timedelta(days=365)
MAX_CHARS = 300


def extract(interview_id: str) -> int:
    """Save one fact per open answer. Safe to run twice: each source turn holds one fact."""
    interview = (
        Interview.unscoped.select_related("study", "participant", "version")
        .filter(id=interview_id)
        .first()
    )
    if interview is None or not interview.study.memory_enabled:
        return 0
    if interview.participant.deleted_at is not None or interview.version is None:
        return 0
    consent = Consent.objects.filter(organization=interview.organization, interview=interview)
    if not consent.filter(given=True).exists():
        return 0
    kinds = {q["id"]: q["kind"] for q in interview.version.questions}
    created = 0
    answers = Answer.objects.filter(organization=interview.organization, interview=interview)
    for answer in answers:
        if kinds.get(answer.question_id) != "open":
            continue
        turn = (
            Turn.objects.filter(organization=interview.organization, answer=answer)
            .order_by("sequence")
            .first()
        )
        if turn is None:
            continue
        try:
            with transaction.atomic():
                MemoryFact.objects.create(
                    organization=interview.organization,
                    participant=interview.participant,
                    study=interview.study,
                    source_turn=turn,
                    question_id=answer.question_id,
                    text_encrypted=encrypt(turn.text[:MAX_CHARS]),
                    expires_at=timezone.now() + KEEP_FOR,
                )
            created += 1
        except IntegrityError:
            pass  # saved by an earlier run
    return created


def recall(participant: Participant) -> list[dict[str, Any]]:
    """Facts for the agent. Nothing for a deleted participant or an expired fact."""
    if participant.deleted_at is not None:
        return []
    facts = MemoryFact.objects.filter(
        organization=participant.organization,
        participant=participant,
        expires_at__gt=timezone.now(),
    ).order_by("created_at")
    return [
        {"question_id": f.question_id, "said": decrypt(f.text_encrypted), "at": f.created_at}
        for f in facts
    ]


def forget_expired() -> int:
    deleted: int = MemoryFact.unscoped.filter(expires_at__lte=timezone.now()).delete()[0]
    return deleted
