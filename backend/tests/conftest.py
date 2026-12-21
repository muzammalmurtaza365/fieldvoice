import uuid

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import Membership, Organization, User


@pytest.fixture(autouse=True)
def fresh_rate_limits():  # type: ignore[no-untyped-def]
    """Rate limits are counted in Redis, which would carry over from one test to the next."""
    cache.clear()


@pytest.fixture(autouse=True)
def isolated_stores(settings, tmp_path):  # type: ignore[no-untyped-def]
    """Files go to a fresh folder, and fakes start each test working normally."""
    from apps.interviews.telephony import FakeTelephony
    from apps.payouts.providers import FakePayoutProvider
    from apps.warehouse.client import get_warehouse

    settings.DELETION_LOG = tmp_path / "deletions.jsonl"
    settings.RECORDINGS_DIR = tmp_path / "recordings"
    FakeTelephony.fail = ""
    FakePayoutProvider.fail = ""
    FakePayoutProvider.PAID_AFTER_SECONDS = 3600  # tests say when the provider pays
    warehouse = get_warehouse()
    if warehouse is not None:
        warehouse.unavailable = False  # type: ignore[attr-defined]
    yield
    FakeTelephony.fail = ""
    FakePayoutProvider.fail = ""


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


@pytest.fixture
def live_study(make_member):  # type: ignore[no-untyped-def]
    """A published study with an open, a scale and a choice question, and one invitation."""
    from apps.interviews.links import link_token
    from apps.interviews.models import Interview
    from apps.participants.models import Participant
    from apps.studies.models import Study
    from apps.studies.services import publish

    client = make_member()
    organization = client.organization
    study = Study.objects.create(
        organization=organization,
        title="Commuting",
        goal="how people get to work",
        draft_questions=[
            {"id": "q_open", "kind": "open", "text": "How do you get to work?", "follow_ups": 1},
            {"id": "q_scale", "kind": "scale", "text": "How happy are you with it?"},
            {
                "id": "q_choice",
                "kind": "choice",
                "text": "How often do you work from home?",
                "options": ["Never", "Sometimes", "Often"],
            },
        ],
    )
    user = User.objects.get(membership__organization=organization)
    publish(study, user)
    study.refresh_from_db()

    def invite() -> tuple[Interview, str]:
        participant = Participant.objects.create(organization=organization)
        interview = Interview.objects.create(
            organization=organization, study=study, participant=participant
        )
        return interview, link_token(interview)

    return client, study, invite
