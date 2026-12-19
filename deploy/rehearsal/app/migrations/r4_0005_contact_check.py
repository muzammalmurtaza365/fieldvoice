import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = [("rehearsal", "0004_contact_index")]
    operations = [
        migrations.AddConstraint("item", models.CheckConstraint(condition=~Q(contact=""), name="item_contact_not_empty")),
    ]
