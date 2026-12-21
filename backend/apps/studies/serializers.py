from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.studies.models import MAX_PAYOUT_MINOR, Study, StudyVersion
from apps.studies.services import clean_questions


class QuestionSerializer(serializers.Serializer[dict[str, Any]]):
    text = serializers.CharField()
    kind = serializers.ChoiceField(choices=["open", "scale", "choice"])
    options = serializers.ListField(child=serializers.CharField(), required=False)


class DraftQuestionSerializer(QuestionSerializer):
    """A question in the builder. A missing id gets one, so answers stay linked to it."""

    id = serializers.CharField(required=False, max_length=40)
    follow_ups = serializers.IntegerField(required=False, min_value=0, max_value=2)


@extend_schema_field(DraftQuestionSerializer(many=True))
class QuestionsField(serializers.JSONField):
    """Stored as JSON, checked by clean_questions, described to clients as a list of questions."""


class StudySerializer(serializers.ModelSerializer[Study]):
    draft_questions = QuestionsField(required=False)
    payout_amount_minor = serializers.IntegerField(
        min_value=0, max_value=MAX_PAYOUT_MINOR, required=False, help_text="in cents; 0 = none"
    )
    payout_currency = serializers.RegexField(r"^[A-Z]{3}$", required=False)
    version = serializers.SerializerMethodField()
    counts = serializers.SerializerMethodField()

    class Meta:
        model = Study
        fields = (
            "id",
            "title",
            "goal",
            "audience",
            "draft_questions",
            "consent_text",
            "memory_enabled",
            "payout_amount_minor",
            "payout_currency",
            "status",
            "version",
            "counts",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "status", "version", "counts", "created_at", "updated_at")

    def validate_draft_questions(self, value: Any) -> list[dict[str, Any]]:
        return clean_questions(value)

    def get_version(self, study: Study) -> int | None:
        version = study.latest_version()
        return version.number if version else None

    @extend_schema_field(serializers.DictField(child=serializers.IntegerField()))
    def get_counts(self, study: Study) -> dict[str, int]:
        return dict(self.context.get("counts", {}).get(study.id, {}))


class StudyVersionSerializer(serializers.ModelSerializer[StudyVersion]):
    questions = QuestionsField(read_only=True)

    class Meta:
        model = StudyVersion
        fields = ("id", "number", "questions", "consent_text", "created_at")


class SuggestionRequestSerializer(serializers.Serializer[dict[str, Any]]):
    count = serializers.IntegerField(min_value=1, max_value=10, default=5)
