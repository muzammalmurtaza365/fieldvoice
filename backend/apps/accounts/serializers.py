from typing import Any

from rest_framework import serializers

from apps.accounts.models import Membership, Organization


class OrganizationSerializer(serializers.ModelSerializer[Organization]):
    role = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = ("id", "name", "role", "created_at")
        read_only_fields = ("id", "role", "created_at")

    def get_role(self, organization: Any) -> str:
        return str(self.context["role"])


class MembershipSerializer(serializers.ModelSerializer[Membership]):
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Membership
        fields = ("id", "email", "role", "created_at")
