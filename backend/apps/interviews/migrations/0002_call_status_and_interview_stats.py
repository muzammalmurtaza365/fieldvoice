"""Expand: phone call state and interview statistics.

The new text columns have db_default and the statistics are nullable, so the release still
serving traffic can insert rows without knowing them. Older rows are filled by the
interview_stats backfill, never here: a migration must stay fast.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_retention_settings"),
        ("interviews", "0001_initial"),
        ("participants", "0001_initial"),
        ("studies", "0002_memory_and_payout_settings"),
    ]

    operations = [
        migrations.AddField(
            model_name="callattempt",
            name="dial_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "None"),
                    ("dialing", "Dialing"),
                    ("placed", "Placed"),
                    ("failed", "Failed"),
                    ("not_placed", "Not Placed"),
                ],
                db_default="",
                default="",
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="callattempt",
            name="provider_call_id",
            field=models.CharField(blank=True, db_default="", default="", max_length=100),
        ),
        migrations.AddField(
            model_name="interview",
            name="duration_seconds",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="interview",
            name="participant_turns",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
