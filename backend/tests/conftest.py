import uuid

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Membership, Organization, User


@pytest.fixture
def make_member(db):  # type: ignore[no-untyped-def]
    def make(role: str = "owner", organization: Organization | None = None) -> APIClient:
        user = User.objects.create_user(f"{uuid.uuid4().hex}@example.com", "a-long-password")
        organization = organization or Organization.objects.create(name="Acme research")
        Membership.objects.create(organization=organization, user=user, role=role)
        client = APIClient()
        client.force_authenticate(user)
        client.organization = organization  # type: ignore[attr-defined]
        return client

    return make
