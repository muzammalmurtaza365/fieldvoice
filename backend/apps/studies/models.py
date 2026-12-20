import uuid
from typing import Any, ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel, TenantQuerySet


class Study(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft"
        LIVE = "live"
        CLOSED = "closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    title = models.CharField(max_length=200)
    goal = models.TextField(blank=True, default="", db_default="")
    audience = models.TextField(blank=True, default="", db_default="")
    # Editable working copy. Publishing freezes it into a StudyVersion.
    draft_questions = models.JSONField(default=list, db_default=[])
    consent_text = models.TextField(blank=True, default="", db_default="")
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT, db_default="draft"
    )
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    def __str__(self) -> str:
        return self.title

    def latest_version(self) -> StudyVersion | None:
        return (
            StudyVersion.objects.filter(organization=self.organization, study=self)
            .order_by("-number")
            .first()
        )


class ImmutableQuerySet(TenantQuerySet):
    def update(self, **kwargs: Any) -> int:
        raise TypeError("A published study version never changes")


class StudyVersion(TenantModel):
    """A published study. Never changes, so results collected with it stay meaningful."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    study = models.ForeignKey(Study, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    questions = models.JSONField()
    consent_text = models.TextField()
    published_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    objects: ClassVar[Any] = ImmutableQuerySet.as_manager()

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["study", "number"], name="studyversion_number"),
        ]

    def __str__(self) -> str:
        return f"{self.study_id} v{self.number}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise TypeError("A published study version never changes")
        super().save(*args, **kwargs)

    def question(self, question_id: str) -> dict[str, Any] | None:
        return next((q for q in self.questions if q["id"] == question_id), None)
