"""Build the index CONCURRENTLY, so writes continue while it is built.

CONCURRENTLY cannot run inside a transaction, so this migration is alone and not atomic. If it
stops halfway it leaves an invalid index; the zero-downtime backend rebuilds it on the next run.
"""

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("interviews", "0002_call_status_and_interview_stats")]

    operations = [
        AddIndexConcurrently(
            model_name="interview",
            index=models.Index(
                fields=["organization", "status", "ended_at"], name="interview_status_ended"
            ),
        ),
    ]
