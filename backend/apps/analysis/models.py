import uuid
from typing import ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel


class AnalysisRun(TenantModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        FAILED = "failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    study = models.ForeignKey("studies.Study", on_delete=models.CASCADE)
    # Hash of the answers analysed. The same answers never produce a second run.
    input_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_default="pending"
    )
    interview_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["study", "input_hash"], name="analysis_once"),
        ]

    def __str__(self) -> str:
        return str(self.id)


class Theme(TenantModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey(AnalysisRun, on_delete=models.CASCADE)
    question_id = models.CharField(max_length=40)
    title = models.CharField(max_length=200)
    summary = models.TextField()
    # Distinct interviews behind the theme. Small groups are hidden in reports.
    interview_count = models.PositiveIntegerField()

    def __str__(self) -> str:
        return self.title


class Evidence(TenantModel):
    """A quote behind a theme. The quote is checked to be an exact part of the turn."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    theme = models.ForeignKey(Theme, on_delete=models.CASCADE)
    turn = models.ForeignKey("interviews.Turn", on_delete=models.CASCADE)
    quote = models.TextField()

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["theme", "turn"], name="evidence_once"),
        ]

    def __str__(self) -> str:
        return str(self.id)
