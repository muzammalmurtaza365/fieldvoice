import uuid
from typing import Any, ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel, TenantQuerySet


class Payout(TenantModel):
    """Money for one verified completed interview. A state machine; see PLAN.md section 13.

    blocked                                    not eligible; final, with the reason
    held -> reserved                           waiting for a pause or a limit to clear
    reserved -> submitting -> submitted -> paid
                           -> failed           the provider refused it
                           -> unknown          no answer: look it up, never send blindly
    """

    class Status(models.TextChoices):
        BLOCKED = "blocked"
        HELD = "held"
        RESERVED = "reserved"
        SUBMITTING = "submitting"
        SUBMITTED = "submitted"
        PAID = "paid"
        FAILED = "failed"
        UNKNOWN = "unknown"

    OPEN: ClassVar = {"held", "reserved", "submitting", "submitted", "unknown"}
    COUNTS_TOWARDS_LIMITS: ClassVar = {"reserved", "submitting", "submitted", "paid", "unknown"}

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    # Kept when the participant is deleted: the money was still paid.
    interview = models.OneToOneField("interviews.Interview", null=True, on_delete=models.SET_NULL)
    participant = models.ForeignKey(
        "participants.Participant", null=True, on_delete=models.SET_NULL
    )
    study = models.ForeignKey("studies.Study", on_delete=models.PROTECT)
    amount_minor = models.PositiveIntegerField()
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=Status.choices)
    # Sent to the provider as its idempotency key, so the same payout can never be paid twice.
    reference = models.CharField(max_length=60, unique=True)
    provider_payout_id = models.CharField(max_length=100, blank=True, default="", db_default="")
    reason = models.CharField(max_length=200, blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="payout_positive"),
        ]
        indexes: ClassVar = [models.Index(fields=["status", "updated_at"], name="payout_status")]

    def __str__(self) -> str:
        return self.reference


class AppendOnlyQuerySet(TenantQuerySet):
    def update(self, **kwargs: Any) -> int:
        raise TypeError("Ledger entries never change")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TypeError("Ledger entries are never deleted")


class LedgerEntry(TenantModel):
    """Every change to a payout's money, in order. Never edited; corrections are new entries."""

    class Kind(models.TextChoices):
        RESERVE = "reserve"  # set aside for an eligible interview
        SUBMIT = "submit"  # the provider accepted it
        PAID = "paid"  # the provider confirmed payment
        RELEASE = "release"  # the reservation was given back: refused or never sent

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    payout = models.ForeignKey(Payout, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount_minor = models.PositiveIntegerField()
    currency = models.CharField(max_length=3)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    objects: ClassVar[Any] = AppendOnlyQuerySet.as_manager()

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            # Each step happens once per payout, so a retried job cannot double count.
            models.UniqueConstraint(fields=["payout", "kind"], name="ledger_step_once"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount_minor}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise TypeError("Ledger entries never change")
        super().save(*args, **kwargs)


class ReconciliationRun(models.Model):
    """A daily comparison of our payouts with the provider's. A mismatch pauses payouts."""

    class Status(models.TextChoices):
        MATCHED = "matched"
        MISMATCH = "mismatch"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices)
    checked = models.PositiveIntegerField()
    # [{"reference": ..., "problem": ...}]: references only, never personal data.
    mismatches = models.JSONField(default=list)
    # Set by a person who looked at the mismatch, which lets payouts start again.
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    def __str__(self) -> str:
        return f"{self.status} {self.created_at}"


class WebhookEvent(models.Model):
    """Every event a provider sent, stored once. Duplicates are answered and ignored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    provider = models.CharField(max_length=30)
    event_id = models.CharField(max_length=100)
    kind = models.CharField(max_length=50)
    reference = models.CharField(max_length=60)
    # True if it matched a payout and moved it on. False events show in reconciliation.
    matched = models.BooleanField(default=False)
    received_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="webhook_once"),
        ]

    def __str__(self) -> str:
        return f"{self.provider} {self.event_id}"
