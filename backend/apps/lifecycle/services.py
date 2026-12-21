"""Verified deletion across every store, and scheduled retention. See PLAN.md section 11.

1. request_deletion marks the participant deleted, which at once blocks calls, exports and
   memory reads, and records a DeletionRequest.
2. run() clears each store as its own step. A finished step is recorded and skipped on retry.
3. verify() counts what is left in every store. It runs again a day later to catch a late write.
"""

import logging
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q, TextField
from django.db.models.functions import Cast
from django.utils import timezone

from apps.accounts.models import Organization, User
from apps.analysis.models import Evidence
from apps.common import outbox
from apps.common.models import IdempotencyKey
from apps.interviews import telephony
from apps.interviews.models import Answer, CallAttempt, Consent, Interview, Turn
from apps.lifecycle.models import DeletionRequest
from apps.lifecycle.stores import DeletionLog, LocalRecordings
from apps.participants.models import ContactPoint, MemoryFact, Participant
from apps.warehouse.client import get_warehouse

logger = logging.getLogger(__name__)
Status = DeletionRequest.Status
STEPS = ("log", "recordings", "vendors", "warehouse", "postgres")
RECHECK_AFTER = timedelta(days=1)
RETENTION_BATCH = 500


def request_deletion(
    participant: Participant, reason: str, user: User | None = None
) -> DeletionRequest:
    """Start deleting a participant. Asking twice returns the first request."""
    with transaction.atomic():
        locked = Participant.objects.select_for_update().get(
            organization=participant.organization, id=participant.id
        )
        existing = DeletionRequest.objects.filter(
            organization=locked.organization, participant_id=locked.id
        ).first()
        if existing:
            found: DeletionRequest = existing
            return found
        locked.deleted_at = timezone.now()
        locked.save(update_fields=["deleted_at"])
        interviews = Interview.objects.filter(organization=locked.organization, participant=locked)
        interview_ids = [str(i) for i in interviews.values_list("id", flat=True)]
        rooms = list(
            CallAttempt.objects.filter(
                organization=locked.organization, interview_id__in=interview_ids
            ).values_list("room_name", flat=True)
        )
        # Ends anything in progress, so no channel adds new turns while stores are cleared.
        interviews.exclude(status__in=Interview.ENDED).update(
            status=Interview.Status.STOPPED, ended_at=timezone.now()
        )
        request = DeletionRequest.objects.create(
            organization=locked.organization,
            participant_id=locked.id,
            analytics_key=locked.analytics_key,
            reason=reason,
            requested_by=user,
            steps={"targets": {"interviews": interview_ids, "rooms": rooms}, "done": []},
        )
        outbox.enqueue(
            "deletion.run", {"request_id": str(request.id)}, dedupe_key=f"del:{request.id}"
        )
        return request


def _mark_done(request: DeletionRequest, step: str) -> None:
    with transaction.atomic():
        fresh = DeletionRequest.objects.select_for_update().get(
            organization=request.organization, id=request.id
        )
        done = [*fresh.steps.get("done", []), step]
        fresh.steps = {**fresh.steps, "done": sorted(set(done))}
        fresh.save(update_fields=["steps"])
        request.steps = fresh.steps


def _step(request: DeletionRequest, step: str) -> None:
    org_id = str(request.organization_id)
    targets = request.steps["targets"]
    key = str(request.analytics_key)
    match step:
        case "log":
            log = DeletionLog()
            if not log.contains(str(request.id)):
                log.append(
                    {
                        "request_id": str(request.id),
                        "organization_id": org_id,
                        "participant_id": str(request.participant_id),
                    }
                )
        case "recordings":
            for interview_id in targets["interviews"]:
                LocalRecordings().delete(org_id, interview_id)
        case "vendors":
            telephony.get_provider().forget(targets["rooms"])
        case "warehouse":
            warehouse = get_warehouse()
            if warehouse is not None:
                for table in ("answers", "interviews"):
                    warehouse.delete_where(table, "participant_key", key)
        case "postgres":
            _delete_from_postgres(request)


def _delete_from_postgres(request: DeletionRequest) -> None:
    organization = request.organization
    interview_ids = request.steps["targets"]["interviews"]
    with transaction.atomic():
        # Saved responses can repeat what a caller sent, so any mentioning them goes too.
        needles = [str(request.participant_id), *interview_ids]
        match = Q()
        for needle in needles:
            match |= Q(body__contains=needle)
        IdempotencyKey.objects.annotate(body=Cast("response_body", TextField())).filter(
            match
        ).delete()
        # Consent.turn is PROTECT, so consents go before the turns they point to.
        Consent.objects.filter(organization=organization, interview_id__in=interview_ids).delete()
        Participant.objects.filter(organization=organization, id=request.participant_id).delete()


def run(request_id: str) -> None:
    request = DeletionRequest.unscoped.select_related("organization").filter(id=request_id).first()
    if request is None or request.status == Status.DONE:
        return
    for step in STEPS:
        if step not in request.steps.get("done", []):
            _step(request, step)  # an exception leaves the step to be retried by the outbox
            _mark_done(request, step)
    with transaction.atomic():
        DeletionRequest.objects.filter(organization=request.organization, id=request.id).update(
            status=Status.VERIFYING
        )
        outbox.enqueue(
            "deletion.verify", {"request_id": request_id}, dedupe_key=f"verify1:{request_id}"
        )


def remaining(request: DeletionRequest) -> dict[str, int]:
    """Everything still found for this participant, by store and table."""
    organization = request.organization
    ids = request.steps["targets"]["interviews"]
    pid = request.participant_id
    found = {
        "postgres.participant": Participant.objects.filter(organization=organization, id=pid),
        "postgres.contact_point": ContactPoint.objects.filter(
            organization=organization, participant_id=pid
        ),
        "postgres.interview": Interview.objects.filter(organization=organization, id__in=ids),
        "postgres.turn": Turn.objects.filter(
            organization=organization, attempt__interview_id__in=ids
        ),
        "postgres.answer": Answer.objects.filter(organization=organization, interview_id__in=ids),
        "postgres.consent": Consent.objects.filter(organization=organization, interview_id__in=ids),
        "postgres.memory": MemoryFact.objects.filter(organization=organization, participant_id=pid),
        "postgres.evidence": Evidence.objects.filter(
            organization=organization, turn__attempt__interview_id__in=ids
        ),
    }
    counts: dict[str, int] = {name: query.count() for name, query in found.items()}
    counts["recordings"] = sum(LocalRecordings().count(str(organization.id), i) for i in ids)
    counts["vendors.telephony"] = telephony.get_provider().count(request.steps["targets"]["rooms"])
    warehouse = get_warehouse()
    if warehouse is not None:
        for table in ("interviews", "answers"):
            counts[f"warehouse.{table}"] = warehouse.count_where(
                table, "participant_key", str(request.analytics_key)
            )
    return counts


def verify(request_id: str) -> None:
    request = DeletionRequest.unscoped.select_related("organization").filter(id=request_id).first()
    if request is None:
        return
    counts = remaining(request)
    left = {name: n for name, n in counts.items() if n}
    with transaction.atomic():
        request = DeletionRequest.objects.select_for_update().get(
            organization=request.organization, id=request.id
        )
        request.checks += 1
        request.remaining = counts
        if left:
            request.status = Status.FAILED
            # Matched by a log-based alert in infra/modules/platform/monitoring.tf.
            logger.error(
                "event=deletion_verification_failed request=%s stores=%s",
                request.id,
                ",".join(sorted(left)),
            )
        elif request.checks == 1:
            # Passed once. Look again tomorrow, to catch an export that was already running.
            outbox.enqueue(
                "deletion.verify",
                {"request_id": request_id},
                dedupe_key=f"verify2:{request_id}",
                delay=RECHECK_AFTER,
            )
        else:
            request.status = Status.DONE
            request.verified_at = timezone.now()
        request.save(update_fields=["checks", "remaining", "status", "verified_at"])


def apply_retention(now: Any = None) -> int:
    """Delete participants with no interview activity within their organization's period."""
    now = now or timezone.now()
    started = 0
    for organization in Organization.objects.filter(legal_hold=False):
        cutoff = now - timedelta(days=organization.retention_days)
        recent = Q(interview__ended_at__gte=cutoff) | Q(
            interview__status__in=[Interview.Status.INVITED, Interview.Status.IN_PROGRESS],
            interview__created_at__gte=cutoff,
        )
        due = (
            Participant.objects.filter(
                organization=organization, deleted_at__isnull=True, created_at__lt=cutoff
            )
            .exclude(recent)
            .order_by("created_at")[:RETENTION_BATCH]
        )
        for participant in due:
            request_deletion(participant, DeletionRequest.Reason.RETENTION)
            started += 1
    if started:
        logger.info("Retention started %s deletions", started)
    return started


def replay(log: DeletionLog | None = None) -> int:
    """After a restore: delete again everyone the log says was deleted. Safe to run twice."""
    replayed = 0
    for entry in (log or DeletionLog()).entries():
        participant = Participant.unscoped.filter(id=entry["participant_id"]).first()
        if participant is None:
            continue
        # The restored DeletionRequest may say "done", but the rows came back: start afresh.
        DeletionRequest.unscoped.filter(participant_id=participant.id).delete()
        request_deletion(participant, DeletionRequest.Reason.REPLAY)
        replayed += 1
    return replayed
