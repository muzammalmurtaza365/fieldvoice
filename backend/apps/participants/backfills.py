"""Data fixes for participants. Run with: python manage.py backfill <name>. See deploy/RUNBOOK.md.

participant_external_ref_key: references were typed by hand in a CRM (" crm-0042 ", "CRM 0042"),
so one person could be imported twice. external_ref_key holds the normalised form. Release B
writes both columns and this fills older rows. Its `pending` also finds rows whose key no longer
matches the reference, which is what a rollback to release A leaves behind: A updates
external_ref alone.
"""

from django.db.models import F, Func, Q, QuerySet, Value
from django.db.models.functions import Upper

from apps.common.backfill import BACKFILLS, Backfill
from apps.participants.models import Participant


def _regexp_replace(expression: object, pattern: str, replacement: str) -> Func:
    return Func(
        expression, Value(pattern), Value(replacement), Value("g"), function="regexp_replace"
    )


# The same rule as normalise_ref(), in SQL, so the database fixes every row in place.
NORMALISED = Upper(
    _regexp_replace(_regexp_replace(F("external_ref"), r"^\s+|\s+$", ""), r"[\s_-]+", "-")
)


def _pending() -> QuerySet[Participant]:
    # A system job across every organization, so it uses the unscoped manager on purpose.
    rows: QuerySet[Participant] = Participant.unscoped.filter(
        Q(external_ref_key__isnull=True) | ~Q(external_ref_key=NORMALISED)
    )
    return rows


BACKFILLS["participant_external_ref_key"] = Backfill(
    pending=_pending,
    values={"external_ref_key": NORMALISED},
    source=("participants_participant", "external_ref"),
    # Release C matches participants on the key, so deploys wait until every row has it.
    required=True,
)
