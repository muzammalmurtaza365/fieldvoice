"""The external_ref data fix, as it would run against production data and rollbacks."""

import pytest
from django.db import connection

from apps.common.backfill import BACKFILLS
from apps.participants.models import Participant
from apps.participants.services import import_participants, normalise_ref

pytestmark = pytest.mark.django_db
fix = BACKFILLS["participant_external_ref_key"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (" crm-0042 ", "CRM-0042"),
        ("CRM 0042", "CRM-0042"),
        ("crm_0042", "CRM-0042"),
        ("crm -- 0042\t", "CRM-0042"),
        ("", ""),
    ],
)
def test_python_and_sql_normalise_the_same_way(make_member, typed: str, expected: str) -> None:  # type: ignore[no-untyped-def]
    organization = make_member().organization
    assert normalise_ref(typed) == expected
    person = Participant.objects.create(organization=organization, external_ref=typed)
    fix.run(pause=0)
    person.refresh_from_db()
    assert person.external_ref_key == expected


def as_release_a(organization, external_ref: str) -> Participant:  # type: ignore[no-untyped-def]
    """Insert the way release A does: it does not know external_ref_key."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO participants_participant"
            " (id, organization_id, external_ref, analytics_key, name_encrypted)"
            " VALUES (uuidv7(), %s, %s, gen_random_uuid(), '') RETURNING id",
            [organization.id, external_ref],
        )
        row = cursor.fetchone()
    assert row is not None
    found: Participant = Participant.objects.get(organization=organization, id=row[0])
    return found


def test_the_backfill_fixes_old_rows_and_rows_written_after_a_rollback(make_member) -> None:  # type: ignore[no-untyped-def]
    organization = make_member().organization
    old = [as_release_a(organization, ref) for ref in (" crm-1 ", "CRM 2", "crm_3")]
    assert all(p.external_ref_key is None for p in old)
    assert fix.run(batch_size=2, pause=0) == 3
    assert fix.is_finished()
    assert sorted(
        Participant.objects.filter(organization=organization).values_list(
            "external_ref_key", flat=True
        )
    ) == ["CRM-1", "CRM-2", "CRM-3"]

    # Rolled back to A: it edits external_ref alone, so the key is now stale, not missing.
    Participant.objects.filter(organization=organization, id=old[0].id).update(external_ref="crm-9")
    as_release_a(organization, "crm 10")
    assert not fix.is_finished()
    assert fix.run(pause=0) == 2
    assert set(
        Participant.objects.filter(organization=organization).values_list(
            "external_ref_key", flat=True
        )
    ) == {"CRM-9", "CRM-2", "CRM-3", "CRM-10"}
    assert fix.run(pause=0) == 0  # running it again changes nothing


def test_new_imports_write_both_columns(make_member) -> None:  # type: ignore[no-untyped-def]
    organization = make_member().organization
    result = import_participants(
        organization, [{"email": "a@example.com", "external_ref": " crm 77 "}]
    )
    person = result.created[0]
    assert person.external_ref == " crm 77 "  # stored as typed
    assert person.external_ref_key == "CRM-77"
    assert fix.is_finished()


def test_deploys_wait_for_the_backfill(make_member) -> None:  # type: ignore[no-untyped-def]
    from django.core.management import call_command
    from django.core.management.base import CommandError

    organization = make_member().organization
    as_release_a(organization, "crm 5")
    with pytest.raises(CommandError, match="participant_external_ref_key"):
        call_command("backfill", check=True)
    call_command("backfill", "participant_external_ref_key", pause=0)
    call_command("backfill", check=True)


def test_an_import_matches_a_messy_ref_and_keeps_the_new_contact(make_member) -> None:  # type: ignore[no-untyped-def]
    from apps.participants.models import ContactPoint

    organization = make_member().organization
    first = import_participants(
        organization, [{"email": "old@example.com", "external_ref": "crm_0042"}]
    ).created[0]
    again = import_participants(
        organization, [{"email": "new@example.com", "external_ref": " CRM 0042 "}]
    )
    assert again.created == []
    assert again.existing == [first]
    assert ContactPoint.objects.filter(organization=organization, participant=first).count() == 2


def test_an_empty_ref_never_matches(make_member) -> None:  # type: ignore[no-untyped-def]
    organization = make_member().organization
    rows = [{"email": "a@example.com"}, {"email": "b@example.com", "external_ref": "  "}]
    assert len(import_participants(organization, rows).created) == 2


def test_refs_never_match_across_organizations(make_member) -> None:  # type: ignore[no-untyped-def]
    one, two = make_member().organization, make_member().organization
    import_participants(one, [{"email": "a@example.com", "external_ref": "CRM-1"}])
    result = import_participants(two, [{"email": "b@example.com", "external_ref": "crm 1"}])
    assert len(result.created) == 1
