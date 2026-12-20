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
    "common.AuditEvent": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "user": Kind.KEY,
        "action": Kind.SYSTEM,
        "target": Kind.KEY,
        "created_at": Kind.SYSTEM,
    },
    "studies.Study": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "title": Kind.CONTENT,
        "goal": Kind.CONTENT,
        "audience": Kind.CONTENT,
        "draft_questions": Kind.CONTENT,
        "consent_text": Kind.CONTENT,
        "status": Kind.SYSTEM,
        "created_by": Kind.KEY,
        "created_at": Kind.SYSTEM,
        "updated_at": Kind.SYSTEM,
    },
    "studies.StudyVersion": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "study": Kind.KEY,
        "number": Kind.SYSTEM,
        "questions": Kind.CONTENT,
        "consent_text": Kind.CONTENT,
        "published_by": Kind.KEY,
        "created_at": Kind.SYSTEM,
    },
    "participants.Participant": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "name_encrypted": Kind.PERSONAL,
        "external_ref": Kind.PERSONAL,
        "analytics_key": Kind.KEY,
        "created_at": Kind.SYSTEM,
    },
    "participants.ContactPoint": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "participant": Kind.KEY,
        "kind": Kind.SYSTEM,
        "value_encrypted": Kind.PERSONAL,
        # A keyed hash. Deleted with the person; a copy lives on in Suppression if they opted out.
        "value_index": Kind.PERSONAL,
        "created_at": Kind.SYSTEM,
    },
    "participants.Suppression": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        # Kept after deletion on purpose: it is how we remember not to contact them.
        "value_index": Kind.KEY,
        "reason": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
    },
    "interviews.Interview": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "study": Kind.KEY,
        "version": Kind.KEY,
        "participant": Kind.KEY,
        "status": Kind.SYSTEM,
        "state": Kind.SYSTEM,
        "ai_calls": Kind.SYSTEM,
        "started_at": Kind.SYSTEM,
        "ended_at": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
    },
    "interviews.CallAttempt": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "interview": Kind.KEY,
        "number": Kind.SYSTEM,
        "channel": Kind.SYSTEM,
        "room_name": Kind.KEY,
        "started_at": Kind.SYSTEM,
        "ended_at": Kind.SYSTEM,
    },
    "interviews.Turn": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "attempt": Kind.KEY,
        "sequence": Kind.SYSTEM,
        "speaker": Kind.SYSTEM,
        "text": Kind.PERSONAL,
        "question_id": Kind.KEY,
        "created_at": Kind.SYSTEM,
    },
    "interviews.Answer": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "interview": Kind.KEY,
        "question_id": Kind.KEY,
        "value": Kind.PERSONAL,
        "updated_at": Kind.SYSTEM,
    },
    "interviews.Consent": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "interview": Kind.KEY,
        "text": Kind.CONTENT,
        "language": Kind.SYSTEM,
        "version_number": Kind.SYSTEM,
        "given": Kind.PERSONAL,
        "turn": Kind.KEY,
        "created_at": Kind.SYSTEM,
    },
    "analysis.AnalysisRun": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "study": Kind.KEY,
        "input_hash": Kind.SYSTEM,
        "status": Kind.SYSTEM,
        "interview_count": Kind.SYSTEM,
        "created_at": Kind.SYSTEM,
        "finished_at": Kind.SYSTEM,
    },
    "analysis.Theme": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "run": Kind.KEY,
        "question_id": Kind.KEY,
        "title": Kind.CONTENT,
        "summary": Kind.CONTENT,
        "interview_count": Kind.SYSTEM,
    },
    "analysis.Evidence": {
        "id": Kind.KEY,
        "organization": Kind.KEY,
        "theme": Kind.KEY,
        "turn": Kind.KEY,
        "quote": Kind.PERSONAL,
    },
}
