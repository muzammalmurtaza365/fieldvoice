"""Data protection screens: delete a participant, see deletions and their checks, retention."""

from typing import Any, cast

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import Membership, Organization, User
from apps.accounts.views import IDEMPOTENCY_HEADER
from apps.common import audit
from apps.common.api import OrganizationMixin
from apps.common.idempotency import idempotent
from apps.lifecycle.models import DeletionRequest
from apps.lifecycle.services import request_deletion
from apps.participants.models import Participant


class DeletionRequestSerializer(serializers.ModelSerializer[DeletionRequest]):
    class Meta:
        model = DeletionRequest
        fields = (
            "id",
            "participant_id",
            "reason",
            "status",
            "steps",
            "remaining",
            "checks",
            "created_at",
            "verified_at",
        )
        read_only_fields = fields


class DataSettingsSerializer(serializers.ModelSerializer[Organization]):
    retention_days = serializers.IntegerField(min_value=30, max_value=3650)

    class Meta:
        model = Organization
        fields = ("retention_days", "legal_hold")


class DeleteParticipantView(OrganizationMixin, GenericAPIView[Any]):
    serializer_class = DeletionRequestSerializer

    @extend_schema(
        operation_id="participants_delete",
        parameters=[IDEMPOTENCY_HEADER],
        request=None,
        responses={202: DeletionRequestSerializer},
    )
    @idempotent(scope=OrganizationMixin.org_scope)
    def post(self, request: Request, org_id: str, participant_id: str) -> Response:
        """Delete a participant from every store. Cannot be undone."""
        participant = Participant.objects.filter(
            organization=self.organization, id=participant_id
        ).first()
        if participant is None:
            raise Http404
        user = cast(User, request.user)
        deletion = request_deletion(participant, DeletionRequest.Reason.REQUEST, user)
        audit.record(self.organization, user, "participant.deleted", str(participant.id))
        return Response(DeletionRequestSerializer(deletion).data, status=202)


class DeletionListView(OrganizationMixin, GenericAPIView[Any]):
    serializer_class = DeletionRequestSerializer

    @extend_schema(operation_id="deletions_list", responses=DeletionRequestSerializer(many=True))
    def get(self, request: Request, org_id: str) -> Response:
        rows = DeletionRequest.objects.filter(organization=self.organization).order_by(
            "-created_at"
        )[:200]
        return Response(DeletionRequestSerializer(rows, many=True).data)


class DataSettingsView(OrganizationMixin, GenericAPIView[Any]):
    serializer_class = DataSettingsSerializer

    @extend_schema(operation_id="data_settings_retrieve")
    def get(self, request: Request, org_id: str) -> Response:
        return Response(DataSettingsSerializer(self.organization).data)

    @extend_schema(operation_id="data_settings_update")
    def patch(self, request: Request, org_id: str) -> Response:
        if self.membership.role != Membership.Role.OWNER:
            raise PermissionDenied("Only owners can change retention.")
        serializer = DataSettingsSerializer(self.organization, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        audit.record(self.organization, cast(User, request.user), "retention.changed", "")
        return Response(serializer.data)
