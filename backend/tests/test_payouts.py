"""Payouts: paid only for verified completed interviews, never twice, always reconciled."""

import json
import threading
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from apps.payouts import services
from apps.payouts.models import LedgerEntry, Payout, ReconciliationRun, WebhookEvent
from apps.payouts.providers import FakePayoutProvider, get_provider
from apps.payouts.webhooks import sign
from tests.helpers import complete, drain
from tests.test_interviews import Participant

pytestmark = pytest.mark.django_db
SECRET = "s" * 40


@pytest.fixture
def paid_study(live_study, settings):  # type: ignore[no-untyped-def]
    settings.PAYOUT_WEBHOOK_SECRET = SECRET
    client, study, invite = live_study
    study.payout_amount_minor = 1500
    study.save()
    return client, study, invite


def payout_for(interview) -> Payout:  # type: ignore[no-untyped-def]
    return Payout.objects.get(organization=interview.organization, interview=interview)


def ledger(payout: Payout) -> list[str]:
    entries = LedgerEntry.objects.filter(organization=payout.organization, payout=payout)
    return sorted(entries.values_list("kind", flat=True))


def test_a_completed_interview_is_paid_once(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    drain()
    payout = payout_for(interview)
    assert payout.status == "submitted"
    assert payout.amount_minor == 1500
    FakePayoutProvider.PAID_AFTER_SECONDS = 0  # the provider pays it
    services.sync()
    payout.refresh_from_db()
    assert payout.status == "paid"
    assert ledger(payout) == ["paid", "reserve", "submit"]
    # Every job again, as after a redelivery: nothing changes.
    services.evaluate(str(interview.id))
    services.submit(str(payout.id))
    assert Payout.objects.filter(organization=payout.organization).count() == 1
    assert len(get_provider().list_recent()) == 1
    assert ledger(payout) == ["paid", "reserve", "submit"]


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        (["no"], "not completed"),
        (["yes", "stop"], "not completed"),
    ],
)
def test_unfinished_interviews_are_blocked_with_a_reason(paid_study, script, reason) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    person = Participant(token)
    person.start()
    for line in script:
        person.say(line)
    services.evaluate(str(interview.id))
    payout = payout_for(interview)
    assert payout.status == "blocked"
    assert reason in payout.reason
    assert ledger(payout) == []


def test_a_deleted_participant_is_not_paid(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    interview.participant.deleted_at = timezone.now()
    interview.participant.save()
    services.evaluate(str(interview.id))
    assert payout_for(interview).status == "blocked"


def test_a_crash_after_submitting_looks_up_instead_of_paying_again(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    FakePayoutProvider.fail = "timeout"  # the provider took it, but the answer was lost
    drain()
    payout = payout_for(interview)
    assert payout.status == "unknown"
    FakePayoutProvider.fail = "down"  # any new send would fail loudly
    FakePayoutProvider.PAID_AFTER_SECONDS = 0
    services.submit(str(payout.id))  # the retried job
    payout.refresh_from_db()
    assert payout.status == "paid"
    assert len(get_provider().list_recent()) == 1


def test_a_refused_payout_releases_its_reservation(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    FakePayoutProvider.fail = "reject"
    drain()
    payout = payout_for(interview)
    assert payout.status == "failed"
    assert ledger(payout) == ["release", "reserve"]


def test_limits_hold_payouts_until_they_clear(paid_study, settings) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    settings.PAYOUT_LIMIT_ORGANIZATION_DAY = 2000
    first, second = invite(), invite()
    complete(first[1])
    complete(second[1])
    drain()
    assert payout_for(first[0]).status == "submitted"
    held = payout_for(second[0])
    assert held.status == "held"
    assert "organization" in held.reason
    assert ledger(held) == []
    assert services.release_held() == 0
    settings.PAYOUT_LIMIT_ORGANIZATION_DAY = 5000
    assert services.release_held() == 1
    drain()
    assert payout_for(second[0]).status == "submitted"


def test_the_switch_holds_payouts(paid_study, settings) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    settings.PAYOUTS_ENABLED = False
    interview, token = invite()
    complete(token)
    drain()
    assert payout_for(interview).status == "held"
    assert get_provider().list_recent() == []


@pytest.mark.django_db(transaction=True)
def test_two_workers_evaluating_at_once_create_one_payout(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    barrier = threading.Barrier(2)
    errors = []

    def evaluate() -> None:
        try:
            barrier.wait()
            from django.db import transaction

            with transaction.atomic():
                services.evaluate(str(interview.id))
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=evaluate) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert Payout.objects.filter(organization=interview.organization).count() == 1


def test_reconciliation_finds_a_mismatch_and_pauses_payouts(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    drain()
    assert services.reconcile().status == "matched"
    payout = payout_for(interview)
    FakePayoutProvider().tamper(payout.reference, amount_minor=99999)
    run = services.reconcile()
    assert run.status == "mismatch"
    assert run.mismatches == [{"reference": payout.reference, "problem": "The amounts differ."}]
    later, later_token = invite()
    complete(later_token)
    drain()
    assert payout_for(later).status == "held"
    ReconciliationRun.objects.filter(id=run.id).update(resolved_at=timezone.now())
    assert services.release_held() == 1


def test_a_payout_that_never_reached_the_provider_is_released(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    FakePayoutProvider.fail = "down"
    drain()
    payout = payout_for(interview)
    assert payout.status == "unknown"
    Payout.objects.filter(organization=payout.organization, id=payout.id).update(
        updated_at=timezone.now() - timedelta(hours=2)
    )
    assert services.reconcile().status == "matched"
    payout.refresh_from_db()
    assert payout.status == "failed"
    assert ledger(payout) == ["release", "reserve"]


def post_webhook(client, event: dict[str, Any], signature: str | None = None):  # type: ignore[no-untyped-def]
    body = json.dumps(event).encode()
    return client.generic(
        "POST",
        "/api/integrations/v1/payouts/webhook",
        body,
        content_type="application/json",
        HTTP_X_PAYOUT_SIGNATURE=signature or sign(body, SECRET),
    )


def test_webhooks_are_verified_and_stored_once(paid_study) -> None:  # type: ignore[no-untyped-def]
    client, _, invite = paid_study
    interview, token = invite()
    complete(token)
    drain()
    payout = payout_for(interview)
    event = {"id": "evt_1", "type": "payout.paid", "data": {"reference": payout.reference}}
    assert post_webhook(client, event, "t=1,v1=forged").status_code == 401
    old = sign(json.dumps(event).encode(), SECRET, at=int(timezone.now().timestamp()) - 3600)
    assert post_webhook(client, event, old).status_code == 401
    FakePayoutProvider.PAID_AFTER_SECONDS = 0
    assert post_webhook(client, event).json() == {"received": True, "duplicate": False}
    assert post_webhook(client, event).json() == {"received": True, "duplicate": True}
    payout.refresh_from_db()
    assert payout.status == "paid"
    assert WebhookEvent.objects.get(event_id="evt_1").matched
    unknown = {"id": "evt_2", "type": "payout.paid", "data": {"reference": "nope"}}
    assert post_webhook(client, unknown).status_code == 200
    assert not WebhookEvent.objects.get(event_id="evt_2").matched


def test_the_ledger_cannot_be_edited(paid_study) -> None:  # type: ignore[no-untyped-def]
    _, _, invite = paid_study
    interview, token = invite()
    complete(token)
    drain()
    entries = LedgerEntry.objects.filter(organization=interview.organization)
    with pytest.raises(TypeError):
        entries.update(amount_minor=1)
    with pytest.raises(TypeError):
        entries.delete()
    entry = entries.first()
    assert entry is not None
    entry.amount_minor = 1
    with pytest.raises(TypeError):
        entry.save()


def test_payout_screen_shows_totals(paid_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = paid_study
    complete(invite()[1])
    drain()
    body = client.get(f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/payouts").json()
    assert body["paused"] is False
    assert {row["kind"]: row["amount_minor"] for row in body["ledger"]} == {
        "reserve": 1500,
        "submit": 1500,
    }
    assert body["payouts"][0]["status"] == "submitted"


def test_the_amount_is_capped(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, _ = live_study
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}"
    assert client.patch(url, {"payout_amount_minor": 100_01}, format="json").status_code == 400
    assert client.patch(url, {"payout_amount_minor": -1}, format="json").status_code == 400
    from django.db import IntegrityError, transaction

    from apps.studies.models import Study

    # The database refuses it too, whatever the API does.
    with pytest.raises(IntegrityError), transaction.atomic():
        Study.objects.filter(organization=study.organization, id=study.id).update(
            payout_amount_minor=100_01
        )
