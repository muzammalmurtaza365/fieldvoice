"""Turn answers into themes. Every theme must cite quotes that exist word for word."""

import hashlib
import logging
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.ai import get_ai
from apps.ai.provider import checked_themes
from apps.analysis.models import AnalysisRun, Evidence, Theme
from apps.common import outbox
from apps.interviews.models import Answer, Interview, Turn
from apps.studies.models import Study

logger = logging.getLogger(__name__)
# Themes backed by fewer interviews than this are hidden, so no one can be singled out.
MIN_GROUP = 5


def _completed(study: Study) -> Any:
    return Interview.objects.filter(
        organization=study.organization, study=study, status=Interview.Status.COMPLETED
    )


def request_run(study: Study) -> AnalysisRun:
    """Start an analysis, or return the one that already covers exactly these answers."""
    answers = Answer.objects.filter(
        organization=study.organization, interview__in=_completed(study)
    ).order_by("id")
    digest = hashlib.sha256()
    for answer_id, updated in answers.values_list("id", "updated_at"):
        digest.update(f"{answer_id}:{updated.isoformat()}".encode())
    try:
        with transaction.atomic():
            run = AnalysisRun.objects.create(
                organization=study.organization,
                study=study,
                input_hash=digest.hexdigest(),
                interview_count=_completed(study).count(),
            )
            outbox.enqueue("analysis.run", {"run_id": str(run.id)})
            return run
    except IntegrityError:
        return AnalysisRun.objects.get(
            organization=study.organization, study=study, input_hash=digest.hexdigest()
        )


@outbox.handler("analysis.run", atomic=False)
def run_analysis(payload: dict[str, Any]) -> None:
    run = AnalysisRun.unscoped.select_related("study").get(id=payload["run_id"])
    if run.status != AnalysisRun.Status.PENDING:
        return  # finished already: running twice changes nothing
    study = run.study
    version = study.latest_version()
    drafts_by_question = {}
    for question in version.questions if version else []:
        if question["kind"] != "open":
            continue
        turns = Turn.objects.filter(
            organization=study.organization,
            speaker=Turn.Speaker.PARTICIPANT,
            question_id=question["id"],
            attempt__interview__in=_completed(study),
        )
        texts = {str(t.id): t.text for t in turns}
        if texts:
            drafts = get_ai().find_themes(question, list(texts.items()))
            drafts_by_question[question["id"]] = (checked_themes(drafts, texts), turns)
    with transaction.atomic():
        run = AnalysisRun.unscoped.select_for_update().get(id=run.id)
        if run.status != AnalysisRun.Status.PENDING:
            return
        for question_id, (drafts, turns) in drafts_by_question.items():
            by_id = {str(t.id): t for t in turns.select_related("attempt")}
            for draft in drafts:
                interviews = {by_id[turn_id].attempt.interview_id for turn_id, _ in draft.quotes}
                theme = Theme.objects.create(
                    organization=study.organization,
                    run=run,
                    question_id=question_id,
                    title=draft.title,
                    summary=draft.summary,
                    interview_count=len(interviews),
                )
                for turn_id, quote in draft.quotes:
                    Evidence.objects.create(
                        organization=study.organization,
                        theme=theme,
                        turn=by_id[turn_id],
                        quote=quote,
                    )
        run.status = AnalysisRun.Status.DONE
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at"])
