"""Outbound calls and the agent API: never a second call, never a call after an opt-out."""

import threading
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.common.crypto import encrypt
from apps.interviews import calls
from apps.interviews.models import CallAttempt, Interview
from apps.interviews.telephony import AGENT_QUEUE, FakeTelephony
from apps.participants.models import ContactPoint
from apps.participants.services import contact_index, opt_out

pytestmark = pytest.mark.django_db
NUMBER = "+447700900123"


def with_phone(interview: Interview) -> Interview:
    ContactPoint.objects.create(
        organization=interview.organization,
        participant=interview.participant,
        kind="phone",
        value_encrypted=encrypt(NUMBER),
        value_index=contact_index("phone", NUMBER),
    )
    return interview


def phone_attempts(interview: Interview) -> list[CallAttempt]:
    return list(
        CallAttempt.objects.filter(
            organization=interview.organization, interview=interview, channel="phone"
        )
    )


def queued_calls() -> int:
    return int(FakeTelephony()._redis().llen(AGENT_QUEUE))


def test_calling_twice_places_one_call(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    interview = with_phone(invite()[0])
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/interviews/{interview.id}/call"
    first = client.post(url, HTTP_IDEMPOTENCY_KEY="call-0001")
    assert first.status_code == 201
    assert first.json()["dial_status"] == "placed"
    # A double click with a new key: the call under way is returned, not a second one.
    again = client.post(url, HTTP_IDEMPOTENCY_KEY="call-0002")
    assert again.json()["attempt_id"] == first.json()["attempt_id"]
    assert len(phone_attempts(interview)) == 1
    assert queued_calls() == 1


def test_refusals_name_the_reason(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    no_phone = invite()[0]
    with pytest.raises(calls.CannotCall, match="no phone"):
        calls.dial(no_phone)
    opted = with_phone(invite()[0])
    opt_out(opted.participant, reason="link")
    with pytest.raises(calls.CannotCall, match="ended"):
        calls.dial(opted)
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/interviews/{no_phone.id}/call"
    response = client.post(url, HTTP_IDEMPOTENCY_KEY="call-0003")
    assert response.status_code == 409
    assert "no phone" in response.json()["detail"]
    assert queued_calls() == 0


def test_another_study_with_an_opted_out_number_is_not_called(live_study) -> None:  # type: ignore[no-untyped-def]
    from apps.participants.models import Suppression

    _, _, invite = live_study
    interview = with_phone(invite()[0])
    Suppression.objects.create(
        organization=interview.organization, value_index=contact_index("phone", NUMBER), reason="x"
    )
    with pytest.raises(calls.CannotCall, match="asked not to be contacted"):
        calls.dial(interview)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("attempt", range(5))
def test_an_opt_out_racing_a_dial_is_never_followed_by_a_call(live_study, attempt) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    barrier = threading.Barrier(2)
    outcome: dict[str, object] = {}

    def dial() -> None:
        barrier.wait()
        try:
            outcome["call"] = calls.dial(interview)
        except calls.CannotCall as error:
            outcome["refused"] = str(error)
        finally:
            connection.close()

    def leave() -> None:
        barrier.wait()
        try:
            opt_out(interview.participant, reason="link")
            outcome["opted_out_at"] = timezone.now()
        finally:
            connection.close()

    threads = [threading.Thread(target=dial), threading.Thread(target=leave)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if "call" in outcome:
        # The dial committed first: the call was placed before the opt-out existed.
        call = outcome["call"]
        assert isinstance(call, CallAttempt)
        assert call.started_at < outcome["opted_out_at"]  # type: ignore[operator]
    else:
        assert queued_calls() == 0
    # Either way, nothing can call them from now on.
    with pytest.raises(calls.CannotCall):
        calls.dial(interview)


def test_a_lost_answer_is_looked_up_not_redialled(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    FakeTelephony.fail = "timeout"
    attempt = calls.dial(interview)
    assert attempt.dial_status == "dialing"
    FakeTelephony.fail = ""
    # A second click while it is unresolved returns the same attempt.
    assert calls.dial(interview).id == attempt.id
    CallAttempt.objects.filter(organization=attempt.organization, id=attempt.id).update(
        started_at=timezone.now() - timedelta(minutes=5)
    )
    assert calls.reconcile_dialing() == 1
    attempt.refresh_from_db()
    assert attempt.dial_status == "placed"
    assert queued_calls() == 1


def test_a_crash_before_the_provider_heard_is_never_redialled(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    # As if the worker died right after committing "dialing".
    attempt = CallAttempt.objects.create(
        organization=interview.organization,
        interview=interview,
        number=1,
        channel="phone",
        room_name=f"interview-{interview.id}-1",
        dial_status="dialing",
        started_at=timezone.now() - timedelta(minutes=5),
    )
    assert calls.reconcile_dialing() == 1
    attempt.refresh_from_db()
    assert attempt.dial_status == "not_placed"
    assert attempt.ended_at is not None
    assert queued_calls() == 0


def test_a_refused_call_can_be_tried_again(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    FakeTelephony.fail = "reject"
    with pytest.raises(calls.CannotCall, match="refused"):
        calls.dial(interview)
    FakeTelephony.fail = ""
    assert calls.dial(interview).dial_status == "placed"
    assert [a.dial_status for a in phone_attempts(interview)] == ["failed", "placed"]


class Agent:
    def __init__(self, token: str) -> None:
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def session(self) -> Any:
        return self.client.post("/api/agent/v1/session")

    def reply(self, after: int, text: str) -> Any:
        return self.client.post(
            "/api/agent/v1/reply", {"after": after, "text": text}, format="json"
        )


def test_the_agent_runs_a_phone_interview(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    attempt = calls.dial(interview)
    agent = Agent(calls.agent_token(attempt))
    opening = agent.session().json()
    assert opening["turns"][0]["text"].startswith("Hello. I'm an AI interviewer")
    assert agent.session().json()["turns"] == opening["turns"]  # reconnecting is harmless
    seen = 1
    for line in ("yes", "I take the bus every day, it takes forty minutes", "4", "Often", "no"):
        response = agent.reply(seen, line)
        assert response.status_code == 200, response.content
        seen = response.json()["turns"][-1]["sequence"]
    assert response.json()["ended"]
    interview.refresh_from_db()
    assert interview.status == "completed"
    assert interview.participant_turns == 5
    # A resent last turn gets the same answer, not a new one.
    assert agent.reply(seen - 2, "no").json()["turns"][-1]["sequence"] == seen


def test_the_agent_api_accepts_only_its_own_live_call(live_study, settings) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    assert Agent("forged").session().status_code == 401
    interview = with_phone(invite()[0])
    attempt = calls.dial(interview)
    agent = Agent(calls.agent_token(attempt))
    assert (
        agent.client.post("/api/agent/v1/hangup", {"reason": "silence"}, format="json").status_code
        == 204
    )
    assert agent.session().status_code == 410
    settings.AGENT_TOKEN_MAX_AGE = -1
    assert Agent(calls.agent_token(attempt)).session().status_code == 401


def test_an_out_of_step_agent_gets_the_transcript(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    agent = Agent(calls.agent_token(calls.dial(interview)))
    agent.session()
    response = agent.reply(7, "yes")
    assert response.status_code == 409
    assert [t["sequence"] for t in response.json()["turns"]] == [1]


def age(attempt: CallAttempt, minutes: int) -> None:
    CallAttempt.unscoped.filter(id=attempt.id).update(
        started_at=timezone.now() - timedelta(minutes=minutes)
    )


def test_a_call_the_agent_never_joined_ends_and_can_be_placed_again(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    first = calls.dial(interview)
    age(first, 2)
    assert calls.end_abandoned() == 0  # the agent may still be on its way
    age(first, 4)
    assert calls.end_abandoned() == 1
    first.refresh_from_db()
    assert first.ended_at is not None
    second = calls.dial(interview)
    assert second.id != first.id
    assert second.dial_status == "placed"
    assert calls.end_abandoned() == 0  # running it again changes nothing


def test_a_call_under_way_is_left_alone_until_it_outlives_any_call(live_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = live_study
    interview = with_phone(invite()[0])
    attempt = calls.dial(interview)
    Agent(calls.agent_token(attempt)).session()  # the agent joined: the opening turn exists
    age(attempt, 20)
    assert calls.end_abandoned() == 0
    age(attempt, 36)
    assert calls.end_abandoned() == 1
    interview.refresh_from_db()
    assert interview.status not in Interview.ENDED  # a new call resumes it
