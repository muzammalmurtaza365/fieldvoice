from typing import Any

from rest_framework import serializers

from apps.interviews.models import Turn


class TurnSerializer(serializers.ModelSerializer[Turn]):
    class Meta:
        model = Turn
        fields = ("sequence", "speaker", "text", "created_at")


class SessionSerializer(serializers.Serializer[dict[str, Any]]):
    organization = serializers.CharField()
    study = serializers.CharField()
    status = serializers.CharField()
    ended = serializers.BooleanField()
    turns = TurnSerializer(many=True)


class ReplyRequestSerializer(serializers.Serializer[dict[str, Any]]):
    after = serializers.IntegerField(min_value=0, help_text="the last turn you have seen")
    text = serializers.CharField(max_length=5000, trim_whitespace=True)


class ReplySerializer(serializers.Serializer[dict[str, Any]]):
    ended = serializers.BooleanField()
    turns = TurnSerializer(many=True)


class TranscriptSerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.CharField()
    consent_given = serializers.BooleanField(allow_null=True)
    answers = serializers.DictField()
    turns = TurnSerializer(many=True)
