import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any

import phonenumbers
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.accounts.models import Organization
from apps.common.crypto import blind_index, encrypt
from apps.participants.models import ContactPoint, Participant, Suppression

MAX_ROWS = 5000
COLUMNS = {"name", "phone", "email", "external_ref"}


def normalise(kind: str, value: str, region: str = "US") -> str:
    value = value.strip()
    if kind == "email":
        validate_email(value)
        return value.lower()
    try:
        number = phonenumbers.parse(value, region)
    except phonenumbers.NumberParseException as error:
        raise ValidationError("not a phone number") from error
    if not phonenumbers.is_valid_number(number):
        raise ValidationError("not a valid phone number")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def normalise_ref(value: str) -> str:
    """One form for a hand-typed reference. Kept in step with the backfill's SQL."""
    return re.sub(r"[\s_-]+", "-", value.strip()).upper()


def contact_index(kind: str, normalised: str) -> str:
    return blind_index(f"contact:{kind}", normalised)


def is_suppressed(organization: Organization, indexes: list[str]) -> bool:
    """True if this organization, or the whole platform, must not contact them."""
    return Suppression.objects.filter(
        Q(organization=organization) | Q(organization__isnull=True), value_index__in=indexes
    ).exists()


@dataclass
class ImportResult:
    created: list[Participant] = field(default_factory=list)
    existing: list[Participant] = field(default_factory=list)
    # Rows that were not imported, with the reason. Shown to the user; never silently dropped.
    skipped: list[dict[str, Any]] = field(default_factory=list)


def read_rows(upload: bytes) -> list[dict[str, str]]:
    try:
        text = upload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValidationError("The file must be UTF-8 CSV") from error
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in reader.fieldnames or []}
    if not headers & {"phone", "email"}:
        raise ValidationError("The file needs a phone or email column")
    if unknown := headers - COLUMNS:
        raise ValidationError(f"Unknown columns: {', '.join(sorted(unknown))}")
    rows = [{k.strip().lower(): (v or "").strip() for k, v in row.items() if k} for row in reader]
    if len(rows) > MAX_ROWS:
        raise ValidationError(f"At most {MAX_ROWS} rows per file")
    return rows


def import_participants(
    organization: Organization, rows: list[dict[str, str]], region: str = "US"
) -> ImportResult:
    """Create participants, or find existing ones by contact details. Runs in one transaction."""
    result = ImportResult()
    seen: set[str] = set()
    for line, row in enumerate(rows, start=2):
        contacts = []
        try:
            for kind in ("phone", "email"):
                if row.get(kind):
                    value = normalise(kind, row[kind], region)
                    contacts.append((kind, value, contact_index(kind, value)))
        except ValidationError as error:
            result.skipped.append({"line": line, "reason": error.messages[0]})
            continue
        if not contacts:
            result.skipped.append({"line": line, "reason": "no phone or email"})
            continue
        indexes = [index for _, _, index in contacts]
        if seen & set(indexes):
            result.skipped.append({"line": line, "reason": "repeats an earlier row"})
            continue
        seen.update(indexes)
        if is_suppressed(organization, indexes):
            result.skipped.append({"line": line, "reason": "asked not to be contacted"})
            continue
        found = (
            ContactPoint.objects.filter(organization=organization, value_index__in=indexes)
            .select_related("participant")
            .first()
        )
        if found:
            result.existing.append(found.participant)
            continue
        ref_key = normalise_ref(row.get("external_ref", ""))[:100]
        same_ref = (
            Participant.objects.filter(
                organization=organization, external_ref_key=ref_key, deleted_at__isnull=True
            ).first()
            if ref_key
            else None
        )
        if same_ref:
            # The same person under new contact details: keep the details, never drop them.
            _add_contacts(organization, same_ref, contacts)
            result.existing.append(same_ref)
            continue
        participant = Participant.objects.create(
            organization=organization,
            name_encrypted=encrypt(row["name"]) if row.get("name") else "",
            external_ref=row.get("external_ref", "")[:100],
            # Written alongside external_ref, so new rows never need the backfill.
            external_ref_key=ref_key,
        )
        _add_contacts(organization, participant, contacts)
        result.created.append(participant)
    return result


def _add_contacts(
    organization: Organization, participant: Participant, contacts: list[tuple[str, str, str]]
) -> None:
    for kind, value, index in contacts:
        ContactPoint.objects.create(
            organization=organization,
            participant=participant,
            kind=kind,
            value_encrypted=encrypt(value),
            value_index=index,
        )


def opt_out(participant: Participant, reason: str) -> None:
    """Never contact this person again, from this organization. Survives their deletion."""
    from apps.interviews.models import Interview

    organization = participant.organization
    with transaction.atomic():
        # The locks calls.dial() takes, in the same order (interview, then number), so an
        # opt-out and a dial never interleave and cannot deadlock.
        list(
            Interview.objects.select_for_update()
            .filter(organization=organization, participant=participant)
            .order_by("id")
            .values_list("id", flat=True)
        )
        indexes = [
            c.value_index
            for c in ContactPoint.objects.select_for_update().filter(
                organization=organization, participant=participant
            )
        ]
        for index in indexes:
            try:
                with transaction.atomic():
                    Suppression.objects.create(
                        organization=organization, value_index=index, reason=reason
                    )
            except IntegrityError:
                pass  # already suppressed
        Interview.objects.filter(organization=organization, participant=participant).exclude(
            status__in=Interview.ENDED
        ).update(status=Interview.Status.OPTED_OUT)
