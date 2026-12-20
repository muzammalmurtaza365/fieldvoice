from collections import defaultdict
from typing import Any, cast

from django.db.models import Count
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from apps.accounts.models import Organization, User
from apps.accounts.views import IDEMPOTENCY_HEADER
from apps.ai import get_ai
from apps.ai.provider import AIUnavailable, clean_question
from apps.common.api import OrganizationMixin
from apps.common.idempotency import idempotent
from apps.interviews.models import Interview
from apps.studies.models import Study
from apps.studies.serializers import (
    QuestionSerializer,
    StudySerializer,
    StudyVersionSerializer,
    SuggestionRequestSerializer,
)
from apps.studies.services import publish


class StudyMixin(OrganizationMixin):
    def study(self, study_id: str) -> Study:
        study: Study = get_object_or_404(
            Study.objects.filter(organization=self.organization), id=study_id
        )
        return study


def status_counts(organization: Organization, studies: list[Study]) -> dict[object, dict[str, int]]:
    counts: dict[object, dict[str, int]] = defaultdict(dict)
    rows = (
        Interview.objects.filter(organization=organization, study__in=studies)
        .values("study_id", "status")
        .annotate(n=Count("id"))
    )
    for row in rows:
        counts[row["study_id"]][row["status"]] = row["n"]
    return counts


class StudyListView(OrganizationMixin, GenericAPIView[Any]):
    serializer_class = StudySerializer

    @extend_schema(operation_id="studies_list", responses=StudySerializer(many=True))
    def get(self, request: Request, org_id: str) -> Response:
        studies = list(Study.objects.filter(organization=self.organization).order_by("-created_at"))
        context = {"counts": status_counts(self.organization, studies)}
        return Response(StudySerializer(studies, many=True, context=context).data)

    @extend_schema(
        operation_id="studies_create",
        parameters=[IDEMPOTENCY_HEADER],
        responses={201: StudySerializer},
    )
    @idempotent(scope=OrganizationMixin.org_scope)
    def post(self, request: Request, org_id: str) -> Response:
        serializer = StudySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(organization=self.organization, created_by=cast(User, request.user))
        return Response(serializer.data, status=201)


class StudyDetailView(StudyMixin, GenericAPIView[Any]):
    serializer_class = StudySerializer

    @extend_schema(operation_id="studies_retrieve")
    def get(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        context = {"counts": status_counts(self.organization, [study])}
        return Response(StudySerializer(study, context=context).data)

    @extend_schema(operation_id="studies_update")
    def patch(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        serializer = StudySerializer(study, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PublishView(StudyMixin, GenericAPIView[Any]):
    serializer_class = StudyVersionSerializer

    @extend_schema(
        operation_id="studies_publish",
        parameters=[IDEMPOTENCY_HEADER],
        request=None,
        responses={201: StudyVersionSerializer},
    )
    @idempotent(scope=OrganizationMixin.org_scope)
    def post(self, request: Request, org_id: str, study_id: str) -> Response:
        version = publish(self.study(study_id), cast(User, request.user))
        return Response(StudyVersionSerializer(version).data, status=201)


class CloseView(StudyMixin, GenericAPIView[Any]):
    serializer_class = StudySerializer

    @extend_schema(operation_id="studies_close", request=None)
    def post(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        study.status = Study.Status.CLOSED
        study.save(update_fields=["status", "updated_at"])
        return Response(StudySerializer(study).data)


class SuggestionThrottle(UserRateThrottle):
    rate = "30/hour"


class SuggestionView(StudyMixin, GenericAPIView[Any]):
    """AI-suggested questions. Nothing is saved: the researcher adds the ones they want."""

    serializer_class = SuggestionRequestSerializer
    throttle_classes = (SuggestionThrottle,)

    @extend_schema(operation_id="studies_suggest", responses=QuestionSerializer(many=True))
    def post(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        serializer = SuggestionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            raw = get_ai().suggest_questions(
                study.goal, study.audience, serializer.validated_data["count"]
            )
        except AIUnavailable:
            return Response({"detail": "Suggestions are unavailable. Try again later."}, 503)
        return Response([q for q in map(clean_question, raw) if q])
