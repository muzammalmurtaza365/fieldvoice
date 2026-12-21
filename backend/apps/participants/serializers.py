from typing import Any

from rest_framework import serializers


class ParticipantImportSerializer(serializers.Serializer[dict[str, Any]]):
    file = serializers.FileField()
    region = serializers.RegexField(r"^[A-Z]{2}$", default="US", help_text="for local numbers")


class SkippedRowSerializer(serializers.Serializer[dict[str, Any]]):
    line = serializers.IntegerField()
    reason = serializers.CharField()


class ImportResultSerializer(serializers.Serializer[dict[str, Any]]):
    created = serializers.IntegerField()
    already_known = serializers.IntegerField()
    invited = serializers.IntegerField()
    skipped = SkippedRowSerializer(many=True)


class StudyParticipantSerializer(serializers.Serializer[dict[str, Any]]):
    interview_id = serializers.UUIDField()
    participant_id = serializers.UUIDField()
    name = serializers.CharField()
    external_ref = serializers.CharField()
    status = serializers.CharField()
    has_phone = serializers.BooleanField()
    deleted = serializers.BooleanField()
    payout_status = serializers.CharField(allow_null=True)
    link = serializers.CharField()
    started_at = serializers.DateTimeField(allow_null=True)
    ended_at = serializers.DateTimeField(allow_null=True)
