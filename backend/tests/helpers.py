from datetime import timedelta

from django.utils import timezone

from apps.common import outbox
from apps.common.models import OutboxMessage
from tests.test_interviews import Participant


def drain(*, later: timedelta = timedelta(0)) -> list[str]:
    """Run queued jobs, and the jobs they queue, as the worker would. Returns their topics."""
    ran: list[str] = []
    for _ in range(30):
        due = OutboxMessage.objects.filter(
            status=OutboxMessage.Status.PENDING, available_at__lte=timezone.now() + later
        ).order_by("created_at")
        batch = list(due.values_list("id", "topic"))
        if not batch:
            return ran
        for message_id, topic in batch:
            outbox.run(str(message_id))
            ran.append(topic)
    raise AssertionError("jobs keep queueing more jobs")


def complete(token: str, story: str = "I take the bus every day, it takes forty minutes") -> None:
    person = Participant(token)
    person.start()
    for line in ("yes", story, "4", "Sometimes", "no, that's all"):
        person.say(line)
    assert person.ended
