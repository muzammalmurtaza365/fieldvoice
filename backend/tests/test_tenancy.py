import re
import uuid

import pytest
from django.db import models
from django.urls import URLPattern, URLResolver, get_resolver

from apps.accounts.models import Membership, Organization
from apps.common.tenancy import UnscopedQuery, _names_organization


def org_urls(patterns: list[URLPattern | URLResolver], prefix: str = "") -> list[str]:
    found = []
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            found += org_urls(pattern.url_patterns, route)
        elif "<uuid:org_id>" in route:
            found.append(route)
    return found


@pytest.mark.django_db
def test_every_organization_endpoint_hides_other_organizations(make_member) -> None:  # type: ignore[no-untyped-def]
    """PLAN.md: every endpoint proves another organization gets a 404."""
    from apps.studies.models import Study

    outsider = make_member()
    other = Organization.objects.create(name="Someone else")
    study = Study.objects.create(organization=other, title="Theirs")
    routes = org_urls(get_resolver().url_patterns)
    assert routes, "no organization endpoints found"
    for route in routes:
        url = "/" + re.sub(r"<uuid:\w+>", lambda _: str(uuid.uuid4()), route)
        url = url.replace(url.split("/")[4], str(other.id), 1)
        # Also try the other organization's real records, not only random ids.
        url = (
            url.replace(
                "/studies/" + url.split("/studies/")[-1].split("/")[0], f"/studies/{study.id}"
            )
            if "/studies/" in url
            else url
        )
        for method in ("get", "post", "put", "patch", "delete"):
            response = getattr(outsider, method)(url, {}, format="json")
            assert response.status_code in (404, 405), (method, route, response.status_code)


@pytest.mark.django_db
def test_members_see_their_organization(make_member) -> None:  # type: ignore[no-untyped-def]
    member = make_member(role="member")
    response = member.get(f"/api/v1/orgs/{member.organization.id}")
    assert response.status_code == 200
    assert response.json()["role"] == "member"


def test_unscoped_queries_fail(settings) -> None:  # type: ignore[no-untyped-def]
    class Thing(models.Model):
        organization = models.ForeignKey(Organization, on_delete=models.CASCADE)

        class Meta:
            app_label = "common"

        def __str__(self) -> str:
            return "thing"

    query = Thing.objects.filter(organization_id=uuid.uuid4()).query
    assert _names_organization(query.where)
    assert not _names_organization(Thing.objects.filter(pk=1).query.where)
    either = models.Q(organization_id=uuid.uuid4()) | models.Q(pk=1)
    assert not _names_organization(Thing.objects.filter(either).query.where)


def test_tenant_queryset_raises_without_organization() -> None:
    from apps.common.tenancy import TenantQuerySet

    queryset = TenantQuerySet(model=Membership)
    with pytest.raises(UnscopedQuery):
        queryset.count()
