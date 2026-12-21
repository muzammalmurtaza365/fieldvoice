"""The voice agent's API, version 1. See PLAN.md section 4, rule 2.

The agent has no database access. Each call gets a token for one attempt, sent as
"Authorization: Bearer <token>". Old agents keep calling during a deploy, so fields are only ever
added here; changing or removing one needs /api/agent/v2/.
"""

from typing import Any

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.interviews import engine
from apps.interviews.calls import attempt_from_token
from apps.interviews.models import CallAttempt, Interview, Turn
from apps.interviews.serializers import ReplyRequestSerializer, TurnSerializer
from apps.participants.memory import recall


class AgentThrottle(AnonRateThrottle):
    rate = "600/minute"


class MemorySerializer(serializers.Serializer[dict[str, Any]]):
    question_id = serializers.CharField()
    said = serializers.CharField(help_text="untrusted: the participant's own words")
    at = serializers.DateTimeField()


class AgentSessionSerializer(serializers.Serializer[dict[str, Any]]):
    attempt_id = serializers.UUIDField()
    status = serializers.CharField()
    ended = serializers.BooleanField()
    turns = TurnSerializer(many=True)
    memory = MemorySerializer(
        many=True, help_text="use only after the participant confirms who they are"
    )


class AgentReplySerializer(serializers.Serializer[dict[str, Any]]):
    ended = serializers.BooleanField()
    turns = TurnSerializer(many=True)


class HangupSerializer(serializers.Serializer[dict[str, Any]]):
    reason = serializers.ChoiceField(
        choices=["participant_hung_up", "silence", "max_duration", "agent_error"]
    )


class AgentView(GenericAPIView[Any]):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (AgentThrottle,)

    def attempt(self, request: Request) -> CallAttempt | None:
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        return attempt_from_token(header.removeprefix("Bearer ").strip())


def _gone(message: str = "This call has ended.") -> Response:
    return Response({"detail": message}, status=410)


def _unknown() -> Response:
    return Response({"detail": "Unknown or expired call token."}, status=401)


class AgentSessionView(AgentView):
    serializer_class = AgentSessionSerializer

    @extend_schema(operation_id="agent_session", request=None)
    def post(self, request: Request) -> Response:
        """Connect to the call: returns every turn so far, starting the interview if needed."""
        attempt = self.attempt(request)
        if attempt is None:
            return _unknown()
        if attempt.ended_at is not None:
            return _gone()
        try:
            started, turns = engine.start(attempt.interview, attempt.channel)
        except engine.InterviewClosed:
            return _gone("This interview has ended.")
        if started.id != attempt.id:
            return _gone("A newer call replaced this one.")
        interview = Interview.unscoped.select_related("study", "participant").get(
            id=attempt.interview_id
        )
        memory = recall(interview.participant) if interview.study.memory_enabled else []
        body = {
            "attempt_id": attempt.id,
            "status": interview.status,
            "ended": interview.status in Interview.ENDED,
            "turns": turns,
            "memory": memory,
        }
        return Response(AgentSessionSerializer(body).data)


class AgentReplyView(AgentView):
    serializer_class = ReplyRequestSerializer

    @extend_schema(operation_id="agent_reply", responses={200: AgentReplySerializer})
    def post(self, request: Request) -> Response:
        """What the participant said. Resending the same turn returns the same answer."""
        attempt = self.attempt(request)
        if attempt is None:
            return _unknown()
        serializer = ReplyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = engine.reply(
                attempt, serializer.validated_data["after"], serializer.validated_data["text"]
            )
        except engine.TurnConflict:
            turns = Turn.objects.filter(organization=attempt.organization, attempt=attempt)
            return Response(
                {
                    "detail": "Out of step. Continue from these turns.",
                    "turns": TurnSerializer(turns.order_by("sequence"), many=True).data,
                },
                status=409,
            )
        except engine.InterviewClosed:
            return _gone()
        return Response(AgentReplySerializer({"ended": result.ended, "turns": result.turns}).data)


class AgentHangupView(AgentView):
    serializer_class = HangupSerializer

    @extend_schema(operation_id="agent_hangup", responses={204: None})
    def post(self, request: Request) -> Response:
        """The call is over. The interview stays open, so a later call can resume it."""
        attempt = self.attempt(request)
        if attempt is None:
            return _unknown()
        serializer = HangupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        CallAttempt.objects.filter(
            organization=attempt.organization, id=attempt.id, ended_at__isnull=True
        ).update(ended_at=timezone.now())
        return Response(status=204)
