from typing import Any, cast

from django.http import Http404
from rest_framework.request import Request

from apps.accounts.models import Membership, Organization, User


class OrganizationMixin:
    """For views under /api/v1/orgs/<org_id>/. Not a member? The organization does not exist."""

    organization: Organization
    membership: Membership

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)  # type: ignore[misc]
        membership = (
            Membership.objects.select_related("organization")
            .filter(organization_id=kwargs["org_id"], user=cast(User, request.user))
            .first()
        )
        if membership is None:
            raise Http404
        self.membership = membership
        self.organization = membership.organization

    def org_scope(self, request: Request) -> str:
        return f"org:{self.organization.id}"
