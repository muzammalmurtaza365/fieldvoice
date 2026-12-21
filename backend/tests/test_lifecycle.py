"""Verified deletion across PostgreSQL, the warehouse, files and vendors; retention; memory."""

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.common.models import IdempotencyKey
from apps.interviews.models import Interview, Turn
from apps.lifecycle import services
from apps.lifecycle.models import DeletionRequest
from apps.lifecycle.stores import DeletionLog, LocalRecordings
from apps.participants.memory import recall
from apps.participants.models import MemoryFact, Participant, Suppression
from apps.participants.services import opt_out
from apps.warehouse import sync
from apps.warehouse.client import FakeWarehouse, get_warehouse
from tests.helpers import complete, drain

pytestmark = pytest.mark.django_db


def warehouse() -> FakeWarehouse:
    found = get_warehouse()
    assert isinstance(found, FakeWarehouse)
    return found


@pytest.fixture
def finished(live_study):  # type: ignore[no-untyped-def]
    """A completed interview with memory on, exported, with a recording on disk."""
    client, study, invite = live_study
    study.memory_enabled = True
    study.save()
    interview, token = invite()
    complete(token)
    drain()
    interview.refresh_from_db()
    folder = LocalRecordings().root / str(interview.organization_id) / str(interview.id)
    folder.mkdir(parents=True)
    (folder / "attempt-1.ogg").write_bytes(b"audio")
    return client, interview


def delete(client, participant_id) -> Any:  # type: ignore[no-untyped-def]
    url = f"/api/v1/orgs/{client.organization.id}/participants/{participant_id}/delete"
    response = client.post(url, HTTP_IDEMPOTENCY_KEY=f"delete-{participant_id}")
    assert response.status_code == 202, response.content
    return response.json()


def test_completion_exports_without_personal_data_and_remembers(finished) -> None:  # type: ignore[no-untyped-def]
    _, interview = finished
    rows = warehouse().rows("interviews")
    assert [r["interview_id"] for r in rows] == [str(interview.id)]
    assert rows[0]["participant_key"] == str(interview.participant.analytics_key)
    assert rows[0]["participant_turns"] == 5
    answers = warehouse().rows("answers")
    # The open answer is free text, so only the scale and the choice leave PostgreSQL.
    assert sorted(a["kind"] for a in answers) == ["choice", "scale"]
    assert "bus" not in str(rows + answers)
    facts = recall(interview.participant)
    assert [f["question_id"] for f in facts] == ["q_open"]
    assert "bus" in facts[0]["said"]


def test_deleting_a_participant_clears_every_store_and_proves_it(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    participant = interview.participant
    IdempotencyKey.objects.create(
        scope="org:x",
        key="k" * 8,
        request_hash="h",
        status_code=201,
        response_body={"interview_id": str(interview.id)},
    )
    body = delete(client, participant.id)
    assert body["status"] == "pending"
    # Marked at once: no memory and no export from this moment, before any store is cleared.
    participant.refresh_from_db()
    assert participant.deleted_at is not None
    assert recall(participant) == []

    drain()
    request = DeletionRequest.objects.get(organization=client.organization, id=body["id"])
    assert request.status == "verifying"
    assert set(request.steps["done"]) == set(services.STEPS)
    assert request.checks == 1
    assert not any(request.remaining.values())
    assert not Participant.unscoped.filter(id=participant.id).exists()
    assert not Turn.unscoped.filter(attempt__interview_id=interview.id).exists()
    assert not MemoryFact.unscoped.exists()
    assert not IdempotencyKey.objects.filter(key="k" * 8).exists()
    assert warehouse().rows("interviews") == []
    assert warehouse().rows("answers") == []
    assert LocalRecordings().count(str(interview.organization_id), str(interview.id)) == 0
    assert DeletionLog().contains(str(request.id))

    drain(later=timedelta(days=2))  # the second check, a day later
    request.refresh_from_db()
    assert request.status == "done"
    assert request.checks == 2
    assert request.verified_at


def test_a_late_export_is_caught_by_the_check(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    row, _answers = sync.interview_rows(interview)
    body = delete(client, interview.participant_id)
    drain()
    # An export that was already running writes after the warehouse step finished.
    warehouse().upsert("interviews", [row], ["interview_id"], "late")
    drain(later=timedelta(days=2))
    request = DeletionRequest.objects.get(organization=client.organization, id=body["id"])
    assert request.status == "failed"
    assert request.remaining["warehouse.interviews"] == 1


def test_a_deleted_participant_is_never_exported_again(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    delete(client, interview.participant_id)
    drain()
    sync.export_interview(str(interview.id))  # a retry of an old export message
    assert warehouse().rows("interviews") == []


def test_deleting_twice_returns_the_first_request(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    first = services.request_deletion(interview.participant, "request")
    again = services.request_deletion(interview.participant, "request")
    assert first.id == again.id
    assert DeletionRequest.objects.filter(organization=client.organization).count() == 1


def test_warehouse_outage_retries_the_step_without_losing_it(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    delete(client, interview.participant_id)
    warehouse().unavailable = True
    with pytest.raises(ConnectionError):
        drain()
    request = DeletionRequest.objects.get(organization=client.organization)
    assert "warehouse" not in request.steps["done"]
    assert "log" in request.steps["done"]
    warehouse().unavailable = False
    drain(later=timedelta(hours=2))
    request.refresh_from_db()
    assert request.status == "verifying"


def test_opt_out_survives_deletion(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    from apps.participants.models import ContactPoint

    ContactPoint.objects.create(
        organization=client.organization,
        participant=interview.participant,
        kind="phone",
        value_encrypted="x",
        value_index="v1:abc",
    )
    opt_out(interview.participant, reason="link")
    delete(client, interview.participant_id)
    drain()
    assert Suppression.objects.filter(value_index="v1:abc").exists()


def test_a_restored_backup_is_deleted_again(finished) -> None:  # type: ignore[no-untyped-def]
    client, interview = finished
    participant_id = interview.participant_id
    delete(client, participant_id)
    drain()
    # A restore brings the rows back, as they were before the deletion.
    Participant.unscoped.create(
        id=participant_id, organization=client.organization, name_encrypted="restored"
    )
    assert services.replay() == 1
    drain()
    assert not Participant.unscoped.filter(id=participant_id).exists()
    assert services.replay() == 0


def test_retention_deletes_only_inactive_people_outside_a_legal_hold(live_study) -> None:  # type: ignore[no-untyped-def]
    client, _, invite = live_study
    organization = client.organization
    organization.retention_days = 30
    organization.save()
    old, _ = invite()
    recent, _ = invite()
    long_ago = timezone.now() - timedelta(days=90)
    Participant.objects.filter(organization=organization).update(created_at=long_ago)
    Interview.objects.filter(organization=organization, id=old.id).update(
        status="completed", ended_at=long_ago, created_at=long_ago
    )
    Interview.objects.filter(organization=organization, id=recent.id).update(
        status="completed", ended_at=timezone.now()
    )

    organization.legal_hold = True
    organization.save()
    assert services.apply_retention() == 0

    organization.legal_hold = False
    organization.save()
    assert services.apply_retention() == 1
    deleted = DeletionRequest.objects.get(organization=organization)
    assert deleted.participant_id == old.participant_id
    assert deleted.reason == "retention"
    assert services.apply_retention() == 0  # already under way


def test_only_owners_change_retention(make_member) -> None:  # type: ignore[no-untyped-def]
    owner = make_member()
    member = make_member(role="member", organization=owner.organization)
    url = f"/api/v1/orgs/{owner.organization.id}/data-settings"
    assert member.patch(url, {"retention_days": 90}, format="json").status_code == 403
    assert owner.patch(url, {"retention_days": 5}, format="json").status_code == 400
    response = owner.patch(url, {"retention_days": 90, "legal_hold": True}, format="json")
    assert response.json() == {"retention_days": 90, "legal_hold": True}
