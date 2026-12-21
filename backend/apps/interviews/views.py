"""Participant endpoints. The signed link is the only credential, so no account is needed."""

from typing import Any

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.accounts.views import IDEMPOTENCY_HEADER
from apps.common import audit
from apps.common.api import OrganizationMixin
from apps.common.idempotency import idempotent
from apps.interviews import calls, engine
from apps.interviews.links import interview_from_token
from apps.interviews.models import Answer, CallAttempt, Consent, Interview, Turn
from apps.interviews.serializers import (
    ReplyRequestSerializer,
    ReplySerializer,
    SessionSerializer,
    TranscriptSerializer,
)
from apps.participants.services import opt_out
from apps.studies.views import StudyMixin


class ParticipantThrottle(AnonRateThrottle):
    rate = "120/minute"


class ParticipantView(GenericAPIView[Any]):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ParticipantThrottle,)

    def interview(self, token: str) -> Interview:
        interview = interview_from_token(token)
        if interview is None:
            raise Http404
        return interview

    def session(self, interview: Interview, turns: list[Turn]) -> Response:
        return Response(
            SessionSerializer(
                {
                    "organization": interview.organization.name,
                    "study": interview.study.title,
                    "status": interview.status,
                    "ended": interview.status in Interview.ENDED,
                    "turns": turns,
                }
            ).data
        )


class SessionView(ParticipantView):
    serializer_class = SessionSerializer

    @extend_schema(operation_id="interview_session")
    def get(self, request: Request, token: str) -> Response:
        """What the participant sees: the latest attempt's turns."""
        interview = self.interview(token)
        attempt = (
            CallAttempt.objects.filter(organization=interview.organization, interview=interview)
            .order_by("-number")
            .first()
        )
        turns = (
            list(
                Turn.objects.filter(organization=interview.organization, attempt=attempt).order_by(
                    "sequence"
                )
            )
            if attempt
            else []
        )
        return self.session(interview, turns)

    @extend_schema(operation_id="interview_start", request=None)
    def post(self, request: Request, token: str) -> Response:
        interview = self.interview(token)
        try:
            _, turns = engine.start(interview, CallAttempt.Channel.TEXT)
        except engine.InterviewClosed:
            interview.refresh_from_db()
            return self.session(interview, [])
        interview.refresh_from_db()
        return self.session(interview, turns)


class ReplyView(ParticipantView):
    serializer_class = ReplyRequestSerializer

    @extend_schema(operation_id="interview_reply", responses={200: ReplySerializer})
    def post(self, request: Request, token: str) -> Response:
        interview = self.interview(token)
        serializer = ReplyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attempt = (
            CallAttempt.objects.filter(
                organization=interview.organization,
                interview=interview,
                channel=CallAttempt.Channel.TEXT,
            )
            .order_by("-number")
            .first()
        )
        if attempt is None:
            return Response({"detail": "Start the interview first."}, status=409)
        try:
            result = engine.reply(
                attempt, serializer.validated_data["after"], serializer.validated_data["text"]
            )
        except engine.TurnConflict:
            return Response({"detail": "Out of step. Reload to continue."}, status=409)
        except engine.InterviewClosed:
            return Response({"detail": "This interview has ended."}, status=410)
        return Response(ReplySerializer({"ended": result.ended, "turns": result.turns}).data)


class OptOutView(ParticipantView):
    serializer_class = SessionSerializer

    @extend_schema(operation_id="interview_opt_out", request=None)
    def post(self, request: Request, token: str) -> Response:
        """Never contact me again. Works before, during or after the interview."""
        interview = self.interview(token)
        opt_out(interview.participant, reason="link")
        interview.refresh_from_db()
        return self.session(interview, [])


class TranscriptView(StudyMixin, GenericAPIView[Any]):
    serializer_class = TranscriptSerializer

    @extend_schema(operation_id="interviews_transcript")
    def get(self, request: Request, org_id: str, study_id: str, interview_id: str) -> Response:
        study = self.study(study_id)
        interview = (
            Interview.objects.filter(organization=self.organization, study=study)
            .filter(id=interview_id)
            .first()
        )
        if interview is None:
            raise Http404
        audit.record(self.organization, request.user, "transcript.viewed", str(interview.id))  # type: ignore[arg-type]
        turns = Turn.objects.filter(
            organization=self.organization, attempt__interview=interview
        ).order_by("attempt__number", "sequence")
        consent = Consent.objects.filter(
            organization=self.organization, interview=interview
        ).first()
        answers = Answer.objects.filter(organization=self.organization, interview=interview)
        return Response(
            TranscriptSerializer(
                {
                    "status": interview.status,
                    "consent_given": consent.given if consent else None,
                    "answers": {a.question_id: a.value for a in answers},
                    "turns": turns,
                }
            ).data
        )


class CallSerializer(serializers.Serializer[dict[str, Any]]):
    attempt_id = serializers.UUIDField(source="id")
    room_name = serializers.CharField()
    dial_status = serializers.CharField()


class CallView(StudyMixin, GenericAPIView[Any]):
    serializer_class = CallSerializer

    @extend_schema(
        operation_id="interviews_call",
        parameters=[IDEMPOTENCY_HEADER],
        request=None,
        responses={201: CallSerializer},
    )
    @idempotent(scope=OrganizationMixin.org_scope)
    def post(self, request: Request, org_id: str, study_id: str, interview_id: str) -> Response:
        """Phone the participant. Refused if they opted out or have no number."""
        study = self.study(study_id)
        interview = Interview.objects.filter(
            organization=self.organization, study=study, id=interview_id
        ).first()
        if interview is None:
            raise Http404
        try:
            attempt = calls.dial(interview)
        except calls.CannotCall as error:
            return Response({"detail": str(error)}, status=409)
        body = {
            "id": attempt.id,
            "room_name": attempt.room_name,
            "dial_status": attempt.dial_status,
        }
        return Response(CallSerializer(body).data, status=201)
