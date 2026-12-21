import uuid
from typing import Any, ClassVar

from django.db import models
from django.db.models.functions import Now

from apps.common.tenancy import TenantModel


class Interview(TenantModel):
    class Status(models.TextChoices):
        INVITED = "invited"
        IN_PROGRESS = "in_progress"
        COMPLETED = "completed"
        DECLINED = "declined"  # said no to consent
        STOPPED = "stopped"  # asked to stop partway
        OPTED_OUT = "opted_out"  # asked never to be contacted
        FLAGGED = "flagged"  # stopped for a person to follow up, e.g. distress

    ENDED: ClassVar = {"completed", "declined", "stopped", "opted_out", "flagged"}

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    study = models.ForeignKey("studies.Study", on_delete=models.PROTECT)
    # Set when the interview starts, then fixed.
    version = models.ForeignKey("studies.StudyVersion", null=True, on_delete=models.PROTECT)
    participant = models.ForeignKey("participants.Participant", on_delete=models.CASCADE)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.INVITED, db_default="invited"
    )
    # Where the conversation is: {"step": ..., "question": index, "follow_ups": n}
    state = models.JSONField(default=dict, db_default={})
    ai_calls = models.PositiveIntegerField(default=0, db_default=0)
    # Written when the interview ends. Older rows are filled by the interview_stats backfill.
    participant_turns = models.PositiveIntegerField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["study", "participant"], name="interview_once"),
        ]
        indexes: ClassVar = [
            # Retention and payouts look for interviews by state and end time.
            models.Index(
                fields=["organization", "status", "ended_at"], name="interview_status_ended"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class DialStatus(models.TextChoices):
    NONE = ""
    DIALING = "dialing"
    PLACED = "placed"
    FAILED = "failed"
    NOT_PLACED = "not_placed"  # the provider never received it; not retried automatically


class CallAttempt(TenantModel):
    class Channel(models.TextChoices):
        TEXT = "text"
        BROWSER_VOICE = "browser_voice"
        PHONE = "phone"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE)
    number = models.PositiveSmallIntegerField()
    channel = models.CharField(max_length=15, choices=Channel.choices)
    # Fixed per attempt, so a crashed worker can find the call again instead of redialling.
    room_name = models.CharField(max_length=100, unique=True)
    # Phone calls only. "dialing" is committed before the provider is contacted, so a crash
    # can never lead to a second call: see calls.py.
    dial_status = models.CharField(
        max_length=12, choices=DialStatus.choices, blank=True, default="", db_default=""
    )
    provider_call_id = models.CharField(max_length=100, blank=True, default="", db_default="")
    started_at = models.DateTimeField(db_default=Now())
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["interview", "number"], name="attempt_number"),
        ]

    def __str__(self) -> str:
        return self.room_name


class Turn(TenantModel):
    class Speaker(models.TextChoices):
        AGENT = "agent"
        PARTICIPANT = "participant"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    attempt = models.ForeignKey(CallAttempt, on_delete=models.CASCADE)
    sequence = models.PositiveIntegerField()
    speaker = models.CharField(max_length=12, choices=Speaker.choices)
    text = models.TextField()
    question_id = models.CharField(max_length=40, blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            # Resending a turn is harmless: the second copy is refused.
            models.UniqueConstraint(fields=["attempt", "sequence"], name="turn_sequence"),
        ]

    def __str__(self) -> str:
        return f"{self.attempt_id} #{self.sequence}"


class Answer(TenantModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE)
    question_id = models.CharField(max_length=40)
    # {"text": ...} for open questions, {"number": 4} for scales, {"choice": "..."} for choices.
    value = models.JSONField()
    source_turns = models.ManyToManyField(Turn)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["interview", "question_id"], name="answer_once"),
        ]

    def __str__(self) -> str:
        return f"{self.interview_id} {self.question_id}"


class Consent(TenantModel):
    """What the participant agreed to, worded exactly as they heard it. Never changed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    interview = models.OneToOneField(Interview, on_delete=models.CASCADE)
    text = models.TextField()
    language = models.CharField(max_length=10)
    version_number = models.PositiveIntegerField()
    given = models.BooleanField()
    turn = models.ForeignKey(Turn, on_delete=models.PROTECT)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    def __str__(self) -> str:
        return str(self.id)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise TypeError("Consent records never change")
        super().save(*args, **kwargs)
