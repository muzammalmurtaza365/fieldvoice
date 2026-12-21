import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import Membership, User
from apps.interviews.models import Interview
from apps.lifecycle.models import DeletionRequest
from apps.participants.models import ContactPoint
from apps.payouts.models import Payout

pytestmark = pytest.mark.django_db


def test_demo_data_is_complete_and_created_once(settings, tmp_path) -> None:  # type: ignore[no-untyped-def]
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")
    settings.DEBUG = True
    password_file = tmp_path / "password"
    call_command("seed_demo", password_file=password_file)
    password = password_file.read_text().strip()
    consultant = User.objects.get(email="consultant@demo.fieldvoice.test")
    assert consultant.check_password(password)
    assert Membership.objects.filter(user=consultant).count() == 2
    statuses = set(Interview.unscoped.values_list("status", flat=True))
    assert {"completed", "declined", "invited"} <= statuses
    assert Payout.unscoped.filter(status="submitted").exists()
    assert DeletionRequest.unscoped.filter(status="verifying").count() == 1
    # Some participants can be called, so the demo shows the Call button.
    assert ContactPoint.unscoped.filter(kind="phone").count() >= 3
    call_command("seed_demo", password_file=password_file)  # nothing new
    assert User.objects.filter(email__endswith="@demo.fieldvoice.test").count() == 6
