import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = []
    operations = [
        migrations.CreateModel("Item", [("id", models.UUIDField(primary_key=True, default=uuid.uuid7)), ("phone", models.TextField())]),
    ]
