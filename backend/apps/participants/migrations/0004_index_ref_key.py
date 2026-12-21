"""Release C: index the normalised reference, built CONCURRENTLY so imports keep writing.

Release C looks participants up by (organization, external_ref_key). CONCURRENTLY cannot run
inside a transaction, so this migration is alone and not atomic. If it stops halfway it leaves an
invalid index; the zero-downtime backend drops and rebuilds it on the next run.

Rollback: switch back to release B. B ignores the index; it costs one write per insert.
"""

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("participants", "0003_external_ref_key")]

    operations = [
        AddIndexConcurrently(
            model_name="participant",
            index=models.Index(
                fields=["organization", "external_ref_key"], name="participant_ref_key"
            ),
        ),
    ]
