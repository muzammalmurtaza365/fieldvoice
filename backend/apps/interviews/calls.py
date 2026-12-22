"""Outbound calls. The only code that can dial. See PLAN.md sections 6 and 11.

dial() locks the phone number, checks suppression and commits the attempt as "dialing" in one
transaction, and only then contacts the provider. opt_out() takes the same lock, so an opt-out
racing a dial is either seen by the dial or happens after the call was already committed.

If the worker dies after "dialing" commits, the call is never placed again automatically:
reconcile_dialing() asks the provider by the fixed room name and records what really happened.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.common.crypto import decrypt
from apps.interviews import telephony
from apps.interviews.models import CallAttempt, DialStatus, Interview
from apps.participants.models import ContactPoint
from apps.participants.services import is_suppressed
from apps.studies.models import Study

logger = logging.getLogger(__name__)
AGENT_SALT = "agent-call"
STUCK_AFTER = timedelta(minutes=2)
# A placed call the agent never joined. Ended, so the person can be called again.
UNANSWERED_AFTER = timedelta(minutes=3)
# Longer than the agent's own limit (30 minutes): an agent that died mid-call never says so.
LONGEST_CALL = timedelta(minutes=35)


class CannotCall(Exception):
    """Shown to the user, so the message names the reason and never personal data."""


def agent_token(attempt: CallAttempt) -> str:
    """Lets the agent act on this one attempt, for a few hours. Nothing else."""
    return signing.TimestampSigner(salt=AGENT_SALT).sign(str(attempt.id))


def attempt_from_token(token: str) -> CallAttempt | None:
    try:
        attempt_id = signing.TimestampSigner(salt=AGENT_SALT).unsign(
            token, max_age=settings.AGENT_TOKEN_MAX_AGE
        )
    except signing.BadSignature:
        return None
    found: CallAttempt | None = (
        CallAttempt.unscoped.select_related("interview", "organization")
        .filter(id=attempt_id)
        .first()
    )
    return found


def dial(interview: Interview) -> CallAttempt:
    """Place a call for this interview, or return the call already under way."""
    with transaction.atomic():
        interview = (
            Interview.objects.select_for_update(of=("self",))
            .select_related("study", "participant")
            .get(organization=interview.organization, id=interview.id)
        )
        organization = interview.organization
        if not (settings.CALLS_ENABLED and settings.INTERVIEWS_ENABLED):
            raise CannotCall("Calling is switched off.")
        if interview.study.status != Study.Status.LIVE:
            raise CannotCall("The study is not live.")
        if interview.status in Interview.ENDED:
            raise CannotCall("This interview has ended.")
        if interview.participant.deleted_at is not None:
            raise CannotCall("This participant has been deleted.")
        active = (
            CallAttempt.objects.filter(organization=organization, interview=interview)
            .filter(channel=CallAttempt.Channel.PHONE, ended_at__isnull=True)
            .exclude(dial_status__in=[DialStatus.FAILED, DialStatus.NOT_PLACED])
            .first()
        )
        if active:
            found: CallAttempt = active
            return found
        # The same lock opt_out() takes. Suppression is checked after it is held.
        phone = (
            ContactPoint.objects.select_for_update()
            .filter(
                organization=organization,
                participant=interview.participant,
                kind=ContactPoint.Kind.PHONE,
            )
            .first()
        )
        if phone is None:
            raise CannotCall("This participant has no phone number.")
        if is_suppressed(organization, [phone.value_index]):
            raise CannotCall("This participant asked not to be contacted.")
        number = decrypt(phone.value_encrypted)
        if settings.TELEPHONY_PROVIDER != "fake" and number not in settings.CALL_ALLOWED_NUMBERS:
            raise CannotCall("Before launch, calls go only to approved test numbers.")
        if interview.version is None:
            interview.version = interview.study.latest_version()
            interview.state = {"step": "consent", "question": 0, "follow_ups": 0, "repeats": 0}
            interview.save(update_fields=["version", "state"])
        number_used = (
            CallAttempt.objects.filter(organization=organization, interview=interview).aggregate(
                m=Max("number")
            )["m"]
            or 0
        ) + 1
        attempt = CallAttempt.objects.create(
            organization=organization,
            interview=interview,
            number=number_used,
            channel=CallAttempt.Channel.PHONE,
            room_name=f"interview-{interview.id}-{number_used}",
            dial_status=DialStatus.DIALING,
        )
    # Committed. From here a crash leaves "dialing", which reconcile_dialing() resolves.
    try:
        placed = telephony.get_provider().place_call(
            attempt.room_name, number, agent_token(attempt)
        )
    except telephony.CallRejected:
        _record(attempt, DialStatus.FAILED, ended=True)
        raise CannotCall("The phone provider refused the call.") from None
    except telephony.ProviderUnavailable:
        logger.warning("Call %s: no answer from the provider; will look it up", attempt.id)
        return attempt
    _record(attempt, DialStatus.PLACED, provider_call_id=placed.provider_call_id)
    return attempt


def _record(
    attempt: CallAttempt, status: str, *, ended: bool = False, provider_call_id: str = ""
) -> None:
    fields: dict[str, object] = {"dial_status": status}
    if provider_call_id:
        fields["provider_call_id"] = provider_call_id
    if ended:
        fields["ended_at"] = timezone.now()
    CallAttempt.objects.filter(organization=attempt.organization, id=attempt.id).filter(
        dial_status=DialStatus.DIALING
    ).update(**fields)
    attempt.refresh_from_db()


def reconcile_dialing() -> int:
    """Settle attempts stuck in "dialing". Never redials: a missed call beats a second one."""
    stuck = CallAttempt.unscoped.filter(
        dial_status=DialStatus.DIALING, started_at__lt=timezone.now() - STUCK_AFTER
    ).select_related("organization")
    settled = 0
    for attempt in stuck:
        try:
            found = telephony.get_provider().find(attempt.room_name)
        except telephony.ProviderUnavailable:
            continue
        if found:
            _record(attempt, DialStatus.PLACED, provider_call_id=found.provider_call_id)
        else:
            _record(attempt, DialStatus.NOT_PLACED, ended=True)
        settled += 1
    return settled


def end_abandoned() -> int:
    """End phone calls no agent is running: never joined, or past the longest possible call.

    Without this a dead call stays open, and every later Call click returns it instead of
    dialling. The interview keeps its turns; a new call resumes it.
    """
    now = timezone.now()
    open_calls = CallAttempt.unscoped.filter(
        channel=CallAttempt.Channel.PHONE, dial_status=DialStatus.PLACED, ended_at__isnull=True
    )
    never_joined = open_calls.filter(started_at__lt=now - UNANSWERED_AFTER, turn__isnull=True)
    too_long = open_calls.filter(started_at__lt=now - LONGEST_CALL)
    # The conditions are checked again in the UPDATE, so an agent joining now is never cut off.
    ended: int = never_joined.update(ended_at=now) + too_long.update(ended_at=now)
    if ended:
        logger.info("event=calls_abandoned count=%s", ended)
    return ended
