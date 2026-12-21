"""The interview, as a state machine. Code decides what comes next; the AI only interprets.

Text chat in the browser and the voice agent both call these functions, so every channel
follows the same rules. Each participant turn is saved before the AI is asked, so a crash loses
nothing, and sending the same turn twice returns the same reply.
"""

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.ai import get_ai
from apps.ai.provider import AIUnavailable, Understanding, checked
from apps.common import outbox
from apps.interviews.models import Answer, CallAttempt, Consent, Interview, Turn
from apps.participants.services import opt_out
from apps.studies.models import Study, StudyVersion

Status = Interview.Status
CONSENT = {"id": "_consent", "kind": "consent", "text": "consent"}
CLOSING = {"id": "_closing", "kind": "open", "text": "anything else"}
MAX_REPEATS = 2

# Approved wording. Changing it changes what participants hear, so it goes through review.
INTRO = (
    "Hello. I'm an AI interviewer, not a person, asking questions for {org} about "
    '"{study}". It takes about {minutes} minutes. Say "stop" at any time to end. {consent} '
    "Do you agree to take part?"
)
DEFAULT_CONSENT = (
    "Your answers are stored securely and used only for this research. You can ask for them "
    "to be deleted."
)
NOT_UNDERSTOOD = "Sorry, I didn't catch that. "
CONFIRM = "Thank you, those are all my questions. Is there anything else you'd like to add?"
THANKS = "Thank you for your time. The interview is complete. You can close this page."
DECLINED = "No problem. Nothing will be recorded. Thank you, and goodbye."
STOPPED = "Of course. We'll stop here. Thank you for your time."
OPTED_OUT = "Understood. You won't be contacted again. Goodbye."
DISTRESS = (
    "I'm going to stop the interview here. It sounds like this may be a difficult time. If you "
    "are in danger, please contact your local emergency number. A member of the research team "
    "may follow up with you. Thank you for talking with me."
)
RESUME = "Welcome back. Let's continue. "
PAUSED = "Sorry, I'm having a technical problem. Please try again in a few minutes."


def _version(interview: Interview) -> StudyVersion:
    if interview.version is None:
        raise InterviewClosed("the interview has no study version")
    return interview.version


class InterviewClosed(Exception):
    pass


class TurnConflict(Exception):
    """The client is out of step: it should reload the transcript and continue from there."""


@dataclass
class Reply:
    turns: list[Turn]
    ended: bool


def _question(interview: Interview) -> dict[str, Any] | None:
    step = interview.state.get("step")
    if step == "consent":
        return CONSENT
    if step == "confirm":
        return CLOSING
    if step == "question":
        questions = _version(interview).questions
        index = interview.state["question"]
        return questions[index] if index < len(questions) else None
    return None


def _say(attempt: CallAttempt, sequence: int, text: str, question_id: str = "") -> Turn:
    return Turn.objects.create(
        organization=attempt.organization,
        attempt=attempt,
        sequence=sequence,
        speaker=Turn.Speaker.AGENT,
        text=text,
        question_id=question_id,
    )


def _next_sequence(attempt: CallAttempt) -> int:
    last = Turn.objects.filter(organization=attempt.organization, attempt=attempt).aggregate(
        m=Max("sequence")
    )["m"]
    return (last or 0) + 1


def _ask(question: dict[str, Any]) -> str:
    text = str(question["text"])
    if question.get("kind") == "scale":
        low, high = question.get("min", 1), question.get("max", 5)
        text += f" Please answer with a number from {low} to {high}."
    if question.get("kind") == "choice":
        text += " The options are: " + ", ".join(question["options"]) + "."
    return text


def _locked(interview_id: Any) -> Interview:
    interview: Interview = (
        Interview.unscoped.select_for_update(of=("self",))
        .select_related("version", "study", "organization", "participant")
        .get(id=interview_id)
    )
    return interview


def start(interview: Interview, channel: str) -> tuple[CallAttempt, list[Turn]]:
    """Open an attempt, or return the open one. Returns its turns so far."""
    with transaction.atomic():
        interview = _locked(interview.id)
        if interview.status in Interview.ENDED:
            raise InterviewClosed
        if not settings.INTERVIEWS_ENABLED or interview.study.status != Study.Status.LIVE:
            raise InterviewClosed
        attempt = (
            CallAttempt.objects.filter(organization=interview.organization, interview=interview)
            .filter(ended_at__isnull=True, channel=channel)
            .order_by("-number")
            .first()
        )
        if attempt:
            turns = list(
                Turn.objects.filter(organization=interview.organization, attempt=attempt).order_by(
                    "sequence"
                )
            )
            # An attempt opened by dial() has no turns until the agent connects.
            return attempt, turns or [_opening(interview, attempt)]
        if interview.version is None:
            interview.version = interview.study.latest_version()
            interview.state = {"step": "consent", "question": 0, "follow_ups": 0, "repeats": 0}
            interview.save(update_fields=["version", "state"])
        CallAttempt.objects.filter(
            organization=interview.organization, interview=interview, ended_at__isnull=True
        ).update(ended_at=timezone.now())
        number = (
            CallAttempt.objects.filter(
                organization=interview.organization, interview=interview
            ).aggregate(m=Max("number"))["m"]
            or 0
        ) + 1
        attempt = CallAttempt.objects.create(
            organization=interview.organization,
            interview=interview,
            number=number,
            channel=channel,
            room_name=f"interview-{interview.id}-{number}",
        )
        return attempt, [_opening(interview, attempt)]


def _opening(interview: Interview, attempt: CallAttempt) -> Turn:
    """The first thing said in an attempt: the AI disclosure and consent, or a resume."""
    version = _version(interview)
    if interview.state["step"] == "consent":
        text = INTRO.format(
            org=interview.organization.name,
            study=interview.study.title,
            minutes=max(2, len(version.questions) * 2),
            consent=version.consent_text or DEFAULT_CONSENT,
        )
    else:
        text = RESUME + _ask(_question(interview) or CLOSING)
    question = _question(interview) or CLOSING
    return _say(attempt, 1, text, question["id"])


def reply(attempt: CallAttempt, after: int, text: str) -> Reply:
    """The participant said `text`, having seen every turn up to sequence `after`."""
    text = text.strip()[:5000]
    organization = attempt.organization
    with transaction.atomic():
        interview = _locked(attempt.interview_id)
        turns = Turn.objects.filter(organization=organization, attempt=attempt)
        existing = turns.filter(sequence=after + 1).first()
        if existing is not None:
            if existing.speaker != Turn.Speaker.PARTICIPANT or existing.text != text:
                raise TurnConflict
            answered = list(turns.filter(sequence__gt=after + 1).order_by("sequence"))
            if answered:  # a resend: return the reply it already got
                return Reply(answered, interview.status in Interview.ENDED)
        else:
            if interview.status in Interview.ENDED or attempt.ended_at:
                raise InterviewClosed
            if after + 1 != _next_sequence(attempt) or not text:
                raise TurnConflict
            question = _question(interview) or CLOSING
            try:
                with transaction.atomic():
                    Turn.objects.create(
                        organization=organization,
                        attempt=attempt,
                        sequence=after + 1,
                        speaker=Turn.Speaker.PARTICIPANT,
                        text=text,
                        question_id=question["id"],
                    )
            except IntegrityError as error:
                raise TurnConflict from error
        step = dict(interview.state)
        question = _question(interview) or CLOSING
        follow_ups_left = int(question.get("follow_ups", 1)) - step.get("follow_ups", 0)

    # Outside the transaction: the AI can take seconds, and nothing is locked meanwhile.
    understanding = _understand(interview, question, text, follow_ups_left)

    with transaction.atomic():
        interview = _locked(attempt.interview_id)
        if interview.state != step:
            raise TurnConflict  # another request moved the interview on
        participant_turn = Turn.objects.get(
            organization=organization, attempt=attempt, sequence=after + 1
        )
        interview.ai_calls += 1
        said = _apply(interview, attempt, participant_turn, question, understanding)
        interview.save()
        ended = interview.status in Interview.ENDED
        if ended:
            attempt.ended_at = timezone.now()
            attempt.save(update_fields=["ended_at"])
            if interview.status == Status.COMPLETED:
                outbox.enqueue("interview.completed", {"interview_id": str(interview.id)})
        sequence = after + 2
        turns_out = []
        for line, question_id in said:
            turns_out.append(_say(attempt, sequence, line, question_id))
            sequence += 1
        return Reply(turns_out, ended)


def _understand(
    interview: Interview, question: dict[str, Any], text: str, follow_ups_left: int
) -> Understanding | None:
    if interview.ai_calls >= settings.INTERVIEW_MAX_AI_CALLS:
        return Understanding("stop")
    try:
        raw = get_ai().understand(question, text, max(follow_ups_left, 0))
    except AIUnavailable:
        return None
    if question["kind"] == "consent":
        return (
            raw
            if raw.intent in {"yes", "no", "stop", "opt_out", "distress"}
            else (Understanding("unclear"))
        )
    return checked(raw, question, max(follow_ups_left, 0))


def _end(interview: Interview, status: str) -> None:
    interview.status = status
    interview.ended_at = timezone.now()
    interview.state = {**interview.state, "step": "done"}
    # Counted before the closing turns are saved, which are the agent's anyway.
    interview.participant_turns = Turn.objects.filter(
        organization=interview.organization,
        attempt__interview=interview,
        speaker=Turn.Speaker.PARTICIPANT,
    ).count()
    if interview.started_at:
        interview.duration_seconds = int(
            (interview.ended_at - interview.started_at).total_seconds()
        )


def _apply(
    interview: Interview,
    attempt: CallAttempt,
    turn: Turn,
    question: dict[str, Any],
    understanding: Understanding | None,
) -> list[tuple[str, str]]:
    """Update the interview and return what the agent says next."""
    state = interview.state
    if understanding is None:
        return [(PAUSED + " " + _ask(question), question["id"])]
    intent = understanding.intent
    if intent == "distress":
        _end(interview, Status.FLAGGED)
        return [(DISTRESS, "")]
    if intent == "opt_out":
        opt_out(interview.participant, reason="said during interview")
        _end(interview, Status.OPTED_OUT)
        return [(OPTED_OUT, "")]
    if intent == "stop":
        _end(interview, Status.STOPPED if state["step"] != "consent" else Status.DECLINED)
        return [(STOPPED, "")]

    if state["step"] == "consent":
        if intent == "unclear" and state.get("repeats", 0) < MAX_REPEATS:
            state["repeats"] = state.get("repeats", 0) + 1
            return [
                (
                    NOT_UNDERSTOOD + 'Do you agree to take part? Please say "yes" or "no".',
                    "_consent",
                )
            ]
        version = _version(interview)
        Consent.objects.create(
            organization=interview.organization,
            interview=interview,
            text=version.consent_text or DEFAULT_CONSENT,
            language="en",
            version_number=version.number,
            given=intent == "yes",
            turn=turn,
        )
        if intent != "yes":
            _end(interview, Status.DECLINED)
            return [(DECLINED, "")]
        interview.status = Status.IN_PROGRESS
        interview.started_at = timezone.now()
        return _move_to(interview, 0)

    if intent == "unclear":
        if state.get("repeats", 0) < MAX_REPEATS:
            state["repeats"] = state.get("repeats", 0) + 1
            return [(NOT_UNDERSTOOD + _ask(question), question["id"])]
        return _advance(interview)

    if intent == "answer" and understanding.value is not None:
        _save_answer(interview, turn, question, understanding.value)
        if understanding.follow_up and state["step"] == "question":
            state["follow_ups"] = state.get("follow_ups", 0) + 1
            state["repeats"] = 0
            return [(understanding.follow_up, question["id"])]
    if state["step"] == "confirm":
        _end(interview, Status.COMPLETED)
        return [(THANKS, "")]
    return _advance(interview)


def _save_answer(
    interview: Interview, turn: Turn, question: dict[str, Any], value: dict[str, Any]
) -> None:
    answer, created = Answer.objects.get_or_create(
        organization=interview.organization,
        interview=interview,
        question_id=question["id"],
        defaults={"value": value},
    )
    if not created:
        if "text" in value and "text" in answer.value:
            answer.value = {"text": f"{answer.value['text']}\n{value['text']}"}
        else:
            answer.value = value
        answer.save()
    answer.source_turns.add(turn)


def _advance(interview: Interview) -> list[tuple[str, str]]:
    if interview.state["step"] == "confirm":
        _end(interview, Status.COMPLETED)
        return [(THANKS, "")]
    return _move_to(interview, interview.state["question"] + 1)


def _move_to(interview: Interview, index: int) -> list[tuple[str, str]]:
    questions = _version(interview).questions
    if index >= len(questions):
        interview.state = {**interview.state, "step": "confirm", "follow_ups": 0, "repeats": 0}
        return [(CONFIRM, CLOSING["id"])]
    interview.state = {"step": "question", "question": index, "follow_ups": 0, "repeats": 0}
    return [(_ask(questions[index]), questions[index]["id"])]
