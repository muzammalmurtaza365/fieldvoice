"""Release B, step 1 of a data fix: add the normalised reference, nullable.

Nullable, so release A (which does not know the column) keeps inserting rows, and a rollback to A
is safe. No data is moved here: migrations must stay fast. The participant_external_ref_key
backfill fills and fixes existing rows in batches while traffic runs.

Rollback: switch back to release A. The column stays, unused; rows A writes get a NULL key, and
the backfill's `pending` finds them, so run the backfill again before releasing C.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("participants", "0002_soft_delete_and_memory"),
    ]

    operations = [
        migrations.AddField(
            model_name="participant",
            name="external_ref_key",
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
    ]
