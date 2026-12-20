from typing import cast

from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import Membership, Organization, User
from apps.accounts.serializers import MembershipSerializer, OrganizationSerializer
from apps.common.api import OrganizationMixin
from apps.common.idempotency import HEADER, idempotent

IDEMPOTENCY_HEADER = OpenApiParameter(HEADER, str, OpenApiParameter.HEADER, required=True)


class OrganizationListView(GenericAPIView[Organization]):
    serializer_class = OrganizationSerializer

    @extend_schema(operation_id="orgs_list", responses=OrganizationSerializer(many=True))
    def get(self, request: Request) -> Response:
        memberships = Membership.objects.filter(user=cast(User, request.user)).select_related(
            "organization"
        )
        return Response(
            [
                OrganizationSerializer(m.organization, context={"role": m.role}).data
                for m in memberships.order_by("organization__name")
            ]
        )

    @extend_schema(
        operation_id="orgs_create",
        parameters=[IDEMPOTENCY_HEADER],
        responses={201: OrganizationSerializer},
    )
    @idempotent(scope=lambda view, request: f"user:{request.user.pk}")
    def post(self, request: Request) -> Response:
        serializer = OrganizationSerializer(data=request.data, context={"role": "owner"})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            organization = serializer.save()
            Membership.objects.create(
                organization=organization, user=cast(User, request.user), role=Membership.Role.OWNER
            )
        return Response(serializer.data, status=201)


class OrganizationDetailView(OrganizationMixin, GenericAPIView[Organization]):
    serializer_class = OrganizationSerializer

    @extend_schema(operation_id="orgs_retrieve")
    def get(self, request: Request, org_id: str) -> Response:
        return Response(
            OrganizationSerializer(self.organization, context={"role": self.membership.role}).data
        )


class MemberListView(OrganizationMixin, GenericAPIView[Membership]):
    serializer_class = MembershipSerializer

    @extend_schema(operation_id="orgs_members_list", responses=MembershipSerializer(many=True))
    def get(self, request: Request, org_id: str) -> Response:
        members = Membership.objects.filter(organization=self.organization).select_related("user")
        return Response(MembershipSerializer(members.order_by("created_at"), many=True).data)
