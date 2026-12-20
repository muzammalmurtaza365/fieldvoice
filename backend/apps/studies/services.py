import uuid
from typing import Any

from django.db import transaction
from django.db.models import Max
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.ai.provider import clean_question
from apps.studies.models import Study, StudyVersion

MAX_QUESTIONS = 30


def clean_questions(raw: Any) -> list[dict[str, Any]]:
    """Validate a list of questions from the builder. Keeps ids, so answers stay linked."""
    if not isinstance(raw, list) or len(raw) > MAX_QUESTIONS:
        raise ValidationError({"draft_questions": f"Send a list of up to {MAX_QUESTIONS}."})
    cleaned, seen = [], set()
    for position, item in enumerate(raw, start=1):
        question = clean_question(item)
        if question is None:
            raise ValidationError({"draft_questions": f"Question {position} is not valid."})
        question_id = str(item.get("id") or "")
        if not question_id or question_id in seen or len(question_id) > 40:
            question_id = f"q_{uuid.uuid4().hex[:10]}"
        seen.add(question_id)
        follow_ups = item.get("follow_ups", 1)
        question["id"] = question_id
        question["follow_ups"] = follow_ups if follow_ups in (0, 1, 2) else 1
        if question["kind"] == "scale":
            question["min"], question["max"] = 1, 5
        cleaned.append(question)
    return cleaned


def publish(study: Study, user: User) -> StudyVersion:
    with transaction.atomic():
        study = Study.objects.select_for_update().get(organization=study.organization, id=study.id)
        if not study.draft_questions:
            raise ValidationError({"draft_questions": "Add at least one question first."})
        if study.status == Study.Status.CLOSED:
            raise ValidationError({"status": "This study is closed."})
        latest = StudyVersion.objects.filter(organization=study.organization, study=study)
        number = (latest.aggregate(m=Max("number"))["m"] or 0) + 1
        version = StudyVersion.objects.create(
            organization=study.organization,
            study=study,
            number=number,
            questions=clean_questions(study.draft_questions),
            consent_text=study.consent_text,
            published_by=user,
        )
        study.status = Study.Status.LIVE
        study.save(update_fields=["status", "updated_at"])
        return version
