from typing import Any

from rest_framework import serializers

from apps.studies.serializers import QuestionsField


class EvidenceSerializer(serializers.Serializer[dict[str, Any]]):
    quote = serializers.CharField()
    interview_id = serializers.UUIDField()
    turn_sequence = serializers.IntegerField()


class ThemeSerializer(serializers.Serializer[dict[str, Any]]):
    question_id = serializers.CharField()
    title = serializers.CharField()
    summary = serializers.CharField()
    interview_count = serializers.IntegerField()
    evidence = EvidenceSerializer(many=True)


class FindingsSerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.CharField(allow_null=True)
    interview_count = serializers.IntegerField()
    hidden_small_groups = serializers.IntegerField()
    # The published questions, so a client can label themes and counts.
    questions = QuestionsField()
    themes = ThemeSerializer(many=True)
    # question id -> answer -> number of interviews
    scales = serializers.DictField(child=serializers.DictField(child=serializers.IntegerField()))
    choices = serializers.DictField(child=serializers.DictField(child=serializers.IntegerField()))
