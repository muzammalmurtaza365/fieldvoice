"""Every column that holds data, what kind of data it is, and how deletion treats it.

A test fails when a model field is missing here, so new personal data cannot appear unnoticed.
Deleting a person (phase 3) uses this list to find everything to remove.
"""

from enum import StrEnum


class Kind(StrEnum):
    KEY = "key"  # identifiers and links between rows
    SYSTEM = "system"  # timestamps, states, counters, settings
    CONTENT = "content"  # written by a customer; not about a participant
    PERSONAL = "personal"  # identifies or describes a person
    SECRET = "secret"  # noqa: S105  # credentials; never exported


INVENTORY: dict[str, dict[str, Kind]] = {
    "accounts.User": {
        "id": Kind.KEY,
        "email": Kind.PERSONAL,
        "password": Kind.SECRET,
        "last_login": Kind.SYSTEM,
        "is_active": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
    },
    "accounts.Organization": {"id": Kind.KEY, "name": Kind.CONTENT, "created_at": Kind.SYSTEM},
    "accounts.Membership": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "user": Kind.KEY,
        "role": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
    },
    "common.IdempotencyKey": {
        "id": Kind.KEY,
        "scope": Kind.KEY,
        "key": Kind.KEY,
        "request_hash": Kind.SYSTEM,
        "status_code": Kind.SYSTEM,
        # Saved responses can repeat anything a caller sent. Deleted after a day.
        "response_body": Kind.PERSONAL,
        "created_at": Kind.SYSTEM,
    },
    "common.OutboxMessage": {
        "id": Kind.KEY,
        "topic": Kind.SYSTEM,
        "payload": Kind.KEY,
        "dedupe_key": Kind.KEY,
        "status": Kind.SYSTEM,
        "attempts": Kind.SYSTEM,
        "available_at": Kind.SYSTEM,
        "sent_at": Kind.SYSTEM,
        "done_at": Kind.SYSTEM,
        "last_error": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
    },
}
