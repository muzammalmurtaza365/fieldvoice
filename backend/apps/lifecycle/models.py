import uuid
from typing import ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel


class DeletionRequest(TenantModel):
    """Deleting one participant from every store, then proving it. See PLAN.md section 11.

    Holds ids only. participant_id is not a foreign key, so the record outlives the person.
    """

    class Status(models.TextChoices):
        PENDING = "pending"  # marked deleted; stores not yet cleared
        VERIFYING = "verifying"  # every store cleared; the check has not passed yet
        DONE = "done"  # the check found nothing left, twice
        FAILED = "failed"  # the check found something; a person must look

    class Reason(models.TextChoices):
        REQUEST = "request"  # the participant or the team asked
        RETENTION = "retention"  # the organization's retention period ran out
        REPLAY = "replay"  # repeated after a backup was restored

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    participant_id = models.UUIDField()
    analytics_key = models.UUIDField()
    reason = models.CharField(max_length=10, choices=Reason.choices)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_default="pending"
    )
    # {"targets": {...ids...}, "done": ["log", "postgres", ...]}
    steps = models.JSONField(default=dict, db_default={})
    # What each check found left, by store and table. All zeros when it passes.
    remaining = models.JSONField(default=dict, db_default={})
    checks = models.PositiveSmallIntegerField(default=0, db_default=0)
    requested_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            # Asking twice returns the first request.
            models.UniqueConstraint(fields=["participant_id"], name="deletion_once"),
        ]

    def __str__(self) -> str:
        return str(self.id)
