from celery import shared_task

from apps.common import outbox


@shared_task(name="outbox.run", ignore_result=True)  # type: ignore[untyped-decorator]
def run_outbox_message(message_id: str) -> None:
    """The only Celery task. Every job goes through the outbox."""
    outbox.run(message_id)
