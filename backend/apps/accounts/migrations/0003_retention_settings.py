"""Expand: retention settings, with db_default so the running release can still insert."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_organization_membership"),
    ]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="legal_hold",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="organization",
            name="retention_days",
            field=models.PositiveIntegerField(db_default=365, default=365),
        ),
    ]
