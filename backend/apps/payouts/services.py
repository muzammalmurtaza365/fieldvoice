"""Payouts for verified completed interviews. See PLAN.md section 13.

Only evaluate() creates a payout, and only from the interview.completed event: neither the agent
nor the AI can start one. Every step checks state first, so a retried job never pays twice, and
the provider gets the payout's fixed reference as its idempotency key.
"""

import logging
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Organization
from apps.common import outbox
from apps.interviews.models import Answer, Consent, Interview
from apps.payouts.models import LedgerEntry, Payout, ReconciliationRun
from apps.payouts.providers import (
    PayoutRejected,
    ProviderPayout,
    ProviderUnavailable,
    get_provider,
)

logger = logging.getLogger(__name__)
Status = Payout.Status
Kind = LedgerEntry.Kind
# A payout the provider never received is released after this long. A person can pay it again.
GIVE_UP_AFTER = timedelta(hours=1)


def reference_for(interview: Interview) -> str:
    return f"fv_{interview.id.hex}"


def paused_by_reconciliation() -> bool:
    return ReconciliationRun.objects.filter(
        status=ReconciliationRun.Status.MISMATCH, resolved_at__isnull=True
    ).exists()


def ineligible(interview: Interview) -> str:
    """Why this interview cannot be paid, or "" if it can."""
    if interview.status != Interview.Status.COMPLETED:
        return "The interview was not completed."
    if interview.participant_id is None or interview.participant.deleted_at is not None:
        return "The participant has been deleted."
    consent = Consent.objects.filter(organization=interview.organization, interview=interview)
    if not consent.filter(given=True).exists():
        return "No consent was recorded."
    questions = {q["id"] for q in (interview.version.questions if interview.version else [])}
    answered = set(
        Answer.objects.filter(organization=interview.organization, interview=interview).values_list(
            "question_id", flat=True
        )
    )
    if missing := questions - answered:
        return f"{len(missing)} of {len(questions)} questions were not answered."
    if (interview.participant_turns or 0) < settings.PAYOUT_MIN_PARTICIPANT_TURNS:
        return "The interview was too short."
    return ""


def _spent_today(organization: Organization, **filters: Any) -> int:
    total = Payout.objects.filter(
        organization=organization,
        status__in=Payout.COUNTS_TOWARDS_LIMITS,
        created_at__gte=timezone.now() - timedelta(days=1),
        **filters,
    ).aggregate(total=Sum("amount_minor"))["total"]
    return int(total or 0)


def hold_reason(payout: Payout) -> str:
    """Why this payout must wait, or "" if it can go. Call with the organization locked."""
    if not settings.PAYOUTS_ENABLED:
        return "Payouts are switched off."
    if paused_by_reconciliation():
        return "Paused: the last reconciliation found a mismatch."
    organization = payout.organization
    participant = _spent_today(organization, participant_id=payout.participant_id)
    if participant + payout.amount_minor > settings.PAYOUT_LIMIT_PARTICIPANT_DAY:
        return "Over the daily limit for this participant."
    if _spent_today(organization) + payout.amount_minor > settings.PAYOUT_LIMIT_ORGANIZATION_DAY:
        return "Over the daily limit for this organization."
    return ""


def _entry(payout: Payout, kind: str) -> None:
    """Record a ledger step once. A repeat is ignored, so retries never double count."""
    try:
        with transaction.atomic():
            LedgerEntry.objects.create(
                organization=payout.organization,
                payout=payout,
                kind=kind,
                amount_minor=payout.amount_minor,
                currency=payout.currency,
            )
    except IntegrityError:
        pass


def _reserve(payout: Payout) -> None:
    payout.status = Status.RESERVED
    payout.reason = ""
    payout.save(update_fields=["status", "reason", "updated_at"])
    _entry(payout, Kind.RESERVE)
    outbox.enqueue("payout.submit", {"payout_id": str(payout.id)})


def evaluate(interview_id: str) -> Payout | None:
    """Create the payout for a completed interview, once. Runs in the outbox's transaction."""
    interview = (
        Interview.unscoped.select_related("study", "participant", "organization", "version")
        .filter(id=interview_id)
        .first()
    )
    if interview is None or interview.study.payout_amount_minor == 0:
        return None
    organization = interview.organization
    # One payout at a time per organization, so two cannot both fit under a limit.
    Organization.objects.select_for_update().get(id=organization.id)
    existing: Payout | None = Payout.objects.filter(
        organization=organization, interview=interview
    ).first()
    if existing:
        return existing
    payout = Payout(
        organization=organization,
        interview=interview,
        participant=interview.participant,
        study=interview.study,
        amount_minor=interview.study.payout_amount_minor,
        currency=interview.study.payout_currency,
        reference=reference_for(interview),
    )
    reason = ineligible(interview)
    if reason:
        # Recorded, never silently skipped: the team sees why each interview was not paid.
        payout.status, payout.reason = Status.BLOCKED, reason
    elif hold := hold_reason(payout):
        payout.status, payout.reason = Status.HELD, hold
    else:
        payout.status = Status.RESERVED
    payout.save()
    if payout.status == Status.RESERVED:
        _reserve(payout)
    return payout


def release_held() -> int:
    """Move held payouts on once their pause or limit has cleared."""
    released = 0
    held = Payout.unscoped.filter(status=Status.HELD).values_list("id", "organization_id")
    for payout_id, organization_id in held[:200]:
        with transaction.atomic():
            Organization.objects.select_for_update().get(id=organization_id)
            payout = Payout.unscoped.select_for_update().get(id=payout_id)
            if payout.status != Status.HELD:
                continue
            reason = hold_reason(payout)
            if reason:
                if reason != payout.reason:
                    payout.reason = reason
                    payout.save(update_fields=["reason", "updated_at"])
                continue
            _reserve(payout)
            released += 1
    return released


def _apply(payout_id: Any, found: ProviderPayout) -> None:
    """Bring our record in line with the provider's. Only ever moves forward."""
    with transaction.atomic():
        payout = Payout.unscoped.select_for_update().get(id=payout_id)
        if payout.status in (Status.PAID, Status.FAILED, Status.BLOCKED):
            return
        if (found.amount_minor, found.currency) != (payout.amount_minor, payout.currency):
            payout.status = Status.UNKNOWN
            payout.reason = "The provider's amount differs from ours."
            payout.save(update_fields=["status", "reason", "updated_at"])
            return
        payout.provider_payout_id = found.provider_id
        if found.status == "failed":
            payout.status, payout.reason = Status.FAILED, "The provider could not pay it."
            _entry(payout, Kind.RELEASE)
        else:
            _entry(payout, Kind.SUBMIT)
            payout.status = Status.SUBMITTED
            if found.status == "paid":
                _entry(payout, Kind.PAID)
                payout.status = Status.PAID
            payout.reason = ""
        payout.save(update_fields=["status", "reason", "provider_payout_id", "updated_at"])


def submit(payout_id: str) -> None:
    with transaction.atomic():
        payout = Payout.unscoped.select_for_update().filter(id=payout_id).first()
        if payout is None or payout.status not in (
            Status.RESERVED,
            Status.SUBMITTING,
            Status.UNKNOWN,
        ):
            return
        fresh = payout.status == Status.RESERVED
        if fresh and (not settings.PAYOUTS_ENABLED or paused_by_reconciliation()):
            payout.status, payout.reason = Status.HELD, "Paused before it was sent."
            payout.save(update_fields=["status", "reason", "updated_at"])
            return
        if fresh:
            # Committed before the provider is contacted. After a crash, we look it up instead.
            payout.status = Status.SUBMITTING
            payout.save(update_fields=["status", "updated_at"])
        recipient = str(payout.participant.analytics_key) if payout.participant else ""
    provider = get_provider()
    if fresh:
        try:
            found = provider.send(payout.reference, payout.amount_minor, payout.currency, recipient)
        except PayoutRejected:
            with transaction.atomic():
                payout = Payout.unscoped.select_for_update().get(id=payout.id)
                payout.status, payout.reason = Status.FAILED, "The provider refused it."
                payout.save(update_fields=["status", "reason", "updated_at"])
                _entry(payout, Kind.RELEASE)
            return
        except ProviderUnavailable:
            Payout.unscoped.filter(id=payout.id, status=Status.SUBMITTING).update(
                status=Status.UNKNOWN, reason="No answer from the provider; checking."
            )
            return
        _apply(payout.id, found)
        return
    # Not fresh: an earlier run may or may not have reached the provider. Ask, never resend.
    result = provider.lookup(payout.reference)
    if result is not None:
        _apply(payout.id, result)
    else:
        Payout.unscoped.filter(id=payout.id, status=Status.SUBMITTING).update(
            status=Status.UNKNOWN, reason="Not found at the provider yet; checking."
        )


def sync() -> int:
    """Pick up provider status changes, in case a webhook was lost."""
    provider = get_provider()
    moved = 0
    waiting = Payout.unscoped.filter(status__in=[Status.SUBMITTED, Status.UNKNOWN])
    for payout in waiting.order_by("updated_at")[:200]:
        try:
            found = provider.lookup(payout.reference)
        except ProviderUnavailable:
            return moved
        if found is not None:
            _apply(payout.id, found)
            moved += 1
    return moved


def reconcile() -> ReconciliationRun:
    """Compare every payout with the provider's records. Any mismatch pauses all payouts."""
    sync()
    provider = get_provider()
    theirs = {p.reference: p for p in provider.list_recent()}
    ours = {
        p.reference: p
        for p in Payout.unscoped.exclude(status__in=[Status.BLOCKED, Status.HELD]).filter(
            created_at__gte=timezone.now() - timedelta(days=30)
        )
    }
    problems: list[dict[str, str]] = []
    for reference, found in theirs.items():
        payout = ours.get(reference)
        if payout is None:
            problems.append(
                {"reference": reference, "problem": "The provider has a payout we did not make."}
            )
        elif (found.amount_minor, found.currency) != (payout.amount_minor, payout.currency):
            problems.append({"reference": reference, "problem": "The amounts differ."})
        elif found.status == "paid" and payout.status != Status.PAID:
            problems.append(
                {"reference": reference, "problem": f"Paid at the provider, {payout.status} here."}
            )
    for reference, payout in ours.items():
        if reference in theirs:
            continue
        if payout.status in (Status.SUBMITTED, Status.PAID):
            problems.append(
                {"reference": reference, "problem": "We recorded it; the provider has no record."}
            )
        elif payout.status in (Status.SUBMITTING, Status.UNKNOWN, Status.RESERVED) and (
            timezone.now() - payout.updated_at > GIVE_UP_AFTER
        ):
            with transaction.atomic():
                locked = Payout.unscoped.select_for_update().get(id=payout.id)
                if locked.status in (Status.SUBMITTING, Status.UNKNOWN, Status.RESERVED):
                    locked.status = Status.FAILED
                    locked.reason = "It never reached the provider. Released."
                    locked.save(update_fields=["status", "reason", "updated_at"])
                    _entry(locked, Kind.RELEASE)
    for payout in Payout.unscoped.filter(status=Status.PAID, reference__in=list(ours)):
        kinds = set(
            LedgerEntry.objects.filter(
                organization_id=payout.organization_id, payout=payout
            ).values_list("kind", flat=True)
        )
        if kinds != {Kind.RESERVE, Kind.SUBMIT, Kind.PAID}:
            problems.append({"reference": payout.reference, "problem": "The ledger is incomplete."})
    run = ReconciliationRun.objects.create(
        status=ReconciliationRun.Status.MISMATCH if problems else ReconciliationRun.Status.MATCHED,
        checked=len(set(ours) | set(theirs)),
        mismatches=problems,
    )
    if problems:
        # Matched by a log-based alert in infra/modules/platform/monitoring.tf.
        logger.error("event=reconciliation_mismatch run=%s count=%s", run.id, len(problems))
    return run
