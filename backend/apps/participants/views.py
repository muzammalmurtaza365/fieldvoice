from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.views import IDEMPOTENCY_HEADER
from apps.common.api import OrganizationMixin
from apps.common.crypto import decrypt
from apps.common.idempotency import idempotent
from apps.interviews.links import link_token
from apps.interviews.models import Interview
from apps.participants.models import ContactPoint
from apps.participants.serializers import (
    ImportResultSerializer,
    ParticipantImportSerializer,
    StudyParticipantSerializer,
)
from apps.participants.services import import_participants, read_rows
from apps.payouts.models import Payout
from apps.studies.views import StudyMixin


class StudyParticipantsView(StudyMixin, GenericAPIView[Any]):
    serializer_class = StudyParticipantSerializer

    @extend_schema(
        operation_id="participants_list", responses=StudyParticipantSerializer(many=True)
    )
    def get(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        interviews = (
            Interview.objects.filter(organization=self.organization, study=study)
            .select_related("participant")
            .order_by("created_at")
        )
        phones = set(
            ContactPoint.objects.filter(
                organization=self.organization,
                kind=ContactPoint.Kind.PHONE,
                participant__interview__study=study,
            ).values_list("participant_id", flat=True)
        )
        payouts = dict(
            Payout.objects.filter(organization=self.organization, study=study).values_list(
                "interview_id", "status"
            )
        )
        rows = [
            {
                "interview_id": i.id,
                "participant_id": i.participant_id,
                "name": decrypt(i.participant.name_encrypted)
                if i.participant.name_encrypted and i.participant.deleted_at is None
                else "",
                "external_ref": i.participant.external_ref,
                "status": i.status,
                "has_phone": i.participant_id in phones,
                "deleted": i.participant.deleted_at is not None,
                "payout_status": payouts.get(i.id),
                "link": f"{settings.PUBLIC_URL}/i/{link_token(i)}",
                "started_at": i.started_at,
                "ended_at": i.ended_at,
            }
            for i in interviews
        ]
        return Response(StudyParticipantSerializer(rows, many=True).data)  # type: ignore[arg-type]


class ImportView(StudyMixin, GenericAPIView[Any]):
    serializer_class = ParticipantImportSerializer
    parser_classes = (MultiPartParser,)

    @extend_schema(
        operation_id="participants_import",
        parameters=[IDEMPOTENCY_HEADER],
        responses={201: ImportResultSerializer},
    )
    @idempotent(scope=OrganizationMixin.org_scope)
    def post(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        serializer = ParticipantImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            rows = read_rows(serializer.validated_data["file"].read())
        except DjangoValidationError as error:
            raise ValidationError({"file": error.messages}) from error
        with transaction.atomic():
            result = import_participants(
                self.organization, rows, serializer.validated_data["region"]
            )
            invited = 0
            for participant in result.created + result.existing:
                _, created = Interview.objects.get_or_create(
                    organization=self.organization, study=study, participant=participant
                )
                invited += created
        body = {
            "created": len(result.created),
            "already_known": len(result.existing),
            "invited": invited,
            "skipped": result.skipped,
        }
        return Response(ImportResultSerializer(body).data, status=201)
