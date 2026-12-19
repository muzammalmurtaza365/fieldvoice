from rest_framework import serializers


class HealthSerializer(serializers.Serializer[dict[str, object]]):
    version = serializers.CharField()


class ReadySerializer(serializers.Serializer[dict[str, object]]):
    ready = serializers.BooleanField()
    version = serializers.CharField()
    database = serializers.BooleanField()
    redis = serializers.BooleanField()
