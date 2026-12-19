import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = [("rehearsal", "0003_contact")]
    operations = [
        migrations.AddIndex("item", models.Index(fields=["contact"], name="item_contact")),
    ]
