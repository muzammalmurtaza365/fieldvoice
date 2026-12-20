import uuid
from typing import ClassVar

from django.db import models
from django.db.models.functions import Now


class IdempotencyKey(models.Model):
    """A request that created something, and the response it got. See PLAN.md section 6."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    # "org:<id>" or "user:<id>": the same key from two callers never collides.
    scope = models.CharField(max_length=64)
    key = models.CharField(max_length=255)
    request_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField()
    # May hold personal data, so it is deleted after a day and covered by data deletion.
    response_body = models.JSONField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["scope", "key"], name="idempotency_scope_key")
        ]
        indexes: ClassVar = [models.Index(fields=["created_at"], name="idempotency_created")]

    def __str__(self) -> str:
        return str(self.id)


class OutboxMessage(models.Model):
    """A job saved in the same transaction as the change that caused it."""

    class Status(models.TextChoices):
        PENDING = "pending"
        SENT = "sent"
        DONE = "done"
        FAILED = "failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    topic = models.CharField(max_length=100)
    # IDs only. Never personal data: payloads are kept for a week and may be logged.
    payload = models.JSONField(default=dict)
    # Optional: a second message with the same key is not created. NULL, not "", so that
    # messages without a key do not collide in the unique constraint.
    dedupe_key = models.CharField(max_length=255, null=True, blank=True)  # noqa: DJ001
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_default="pending"
    )
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    available_at = models.DateTimeField(db_default=Now())
    sent_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["dedupe_key"], name="outbox_dedupe_key"),
        ]
        indexes: ClassVar = [
            models.Index(
                fields=["available_at"],
                name="outbox_waiting",
                condition=models.Q(status__in=["pending", "sent"]),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.topic} {self.id}"


class AuditEvent(models.Model):
    """Access to transcripts and exports. See PLAN.md section 10."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE)
    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=50)
    target = models.CharField(max_length=100)
    created_at = models.DateTimeField(db_default=Now())

    def __str__(self) -> str:
        return f"{self.action} {self.target}"
