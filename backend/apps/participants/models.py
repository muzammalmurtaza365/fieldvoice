import uuid
from typing import ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel


class Participant(TenantModel):
    """A person an organization may interview. Personal fields are encrypted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    name_encrypted = models.TextField(blank=True, default="", db_default="")
    external_ref = models.CharField(max_length=100, blank=True, default="", db_default="")
    # external_ref normalised: "crm 0042 " -> "CRM-0042". Nullable: release A does not write it,
    # and the participant_external_ref_key backfill fills older rows.
    external_ref_key = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    # The only participant identifier that may leave PostgreSQL, for example to BigQuery.
    analytics_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Set when deletion starts. From then on: no calls, no exports, no memory reads.
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [
            models.Index(fields=["organization", "external_ref_key"], name="participant_ref_key")
        ]

    def __str__(self) -> str:
        return str(self.id)


class ContactPoint(TenantModel):
    class Kind(models.TextChoices):
        PHONE = "phone"
        EMAIL = "email"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    value_encrypted = models.TextField()
    # Keyed hash of the normalised value: finds duplicates and opt-outs without decrypting.
    value_index = models.CharField(max_length=80)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["organization", "value_index"], name="contactpoint_once_per_org"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.id}"


class Suppression(models.Model):
    """Do not contact. Keeps only a keyed hash, so it outlives the participant's deletion.

    organization is null for a platform-wide opt-out.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization", null=True, blank=True, on_delete=models.CASCADE
    )
    value_index = models.CharField(max_length=80)
    reason = models.CharField(max_length=30)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["organization", "value_index"],
                name="suppression_once",
                nulls_distinct=False,
            ),
        ]
        indexes: ClassVar = [models.Index(fields=["value_index"], name="suppression_lookup")]

    def __str__(self) -> str:
        return str(self.id)


class MemoryFact(TenantModel):
    """Something a participant said, kept for their next interview with the same organization.

    Only when the study turned memory on and the participant consented. Each fact points to the
    turn it came from, expires, and is treated as untrusted input when it is read back.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE)
    study = models.ForeignKey("studies.Study", on_delete=models.CASCADE)
    source_turn = models.OneToOneField("interviews.Turn", on_delete=models.CASCADE)
    question_id = models.CharField(max_length=40)
    text_encrypted = models.TextField()
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    def __str__(self) -> str:
        return str(self.id)
