import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = [("rehearsal", "0002_language")]
    operations = [
        migrations.AddField("item", "contact", models.TextField(null=True)),
    ]
