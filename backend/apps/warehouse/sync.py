"""Copy completed interviews to the warehouse. See PLAN.md section 11.

Runs from the outbox, so a warehouse outage only delays exports: interviews carry on, and the
message is retried with backoff. A daily reconciliation re-sends anything still missing.
"""

import logging
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.common import outbox
from apps.interviews.models import Answer, CallAttempt, Interview
from apps.warehouse.client import get_warehouse

logger = logging.getLogger(__name__)
RECONCILE_DAYS = 7


class WarehouseNotConfigured(Exception):
    """Retried later. Raised rather than skipped, so no export is silently lost."""


def interview_rows(interview: Interview) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    now = timezone.now().isoformat()
    participant_key = str(interview.participant.analytics_key)
    channel = (
        CallAttempt.objects.filter(organization=interview.organization, interview=interview)
        .order_by("-number")
        .values_list("channel", flat=True)
        .first()
    )
    row = {
        "interview_id": str(interview.id),
        "organization_id": str(interview.organization_id),
        "study_id": str(interview.study_id),
        "study_version": interview.version.number if interview.version else None,
        "participant_key": participant_key,
        "status": interview.status,
        "channel": channel,
        "started_at": interview.started_at.isoformat() if interview.started_at else None,
        "ended_at": interview.ended_at.isoformat() if interview.ended_at else None,
        "participant_turns": interview.participant_turns,
        "duration_seconds": interview.duration_seconds,
        "exported_at": now,
    }
    answers = []
    questions = {q["id"]: q for q in (interview.version.questions if interview.version else [])}
    for answer in Answer.objects.filter(organization=interview.organization, interview=interview):
        kind = questions.get(answer.question_id, {}).get("kind")
        # Open answers are free text, which never leaves PostgreSQL.
        if kind not in ("scale", "choice"):
            continue
        answers.append(
            {
                "interview_id": str(interview.id),
                "organization_id": str(interview.organization_id),
                "study_id": str(interview.study_id),
                "participant_key": participant_key,
                "question_id": answer.question_id,
                "kind": kind,
                "number": answer.value.get("number"),
                "choice": answer.value.get("choice"),
                "exported_at": now,
            }
        )
    return row, answers


def export_interview(interview_id: str) -> None:
    interview = (
        Interview.unscoped.select_related("participant", "version", "organization")
        .filter(id=interview_id)
        .first()
    )
    # Deleted, or being deleted: never export again, or deletion would be undone.
    if interview is None or interview.participant.deleted_at is not None:
        return
    warehouse = get_warehouse()
    if warehouse is None:
        raise WarehouseNotConfigured
    row, answers = interview_rows(interview)
    job = f"{interview.id}-{interview.status}".replace("-", "_")
    warehouse.upsert("interviews", [row], ["interview_id"], job)
    warehouse.upsert("answers", answers, ["interview_id", "question_id"], job)


@outbox.handler("warehouse.export_interview", atomic=False)
def export_interview_handler(payload: dict[str, Any]) -> None:
    export_interview(payload["interview_id"])


def reconcile() -> int:
    """Re-send completed interviews of the last week that the warehouse does not have."""
    warehouse = get_warehouse()
    if warehouse is None:
        return 0
    try:
        exported = warehouse.keys("interviews", "interview_id", RECONCILE_DAYS)
    except Exception:
        logger.warning("Warehouse reconciliation skipped: warehouse unavailable")
        return 0
    since = timezone.now() - timedelta(days=RECONCILE_DAYS)
    completed = Interview.unscoped.filter(
        status=Interview.Status.COMPLETED,
        ended_at__gte=since,
        participant__deleted_at__isnull=True,
    ).values_list("id", flat=True)
    missing = [str(i) for i in completed if str(i) not in exported]
    today = timezone.now().date().isoformat()
    with transaction.atomic():
        for interview_id in missing:
            outbox.enqueue(
                "warehouse.export_interview",
                {"interview_id": interview_id},
                dedupe_key=f"export-retry:{interview_id}:{today}",
            )
    if missing:
        logger.info("Warehouse reconciliation re-sent %s interviews", len(missing))
    return len(missing)
