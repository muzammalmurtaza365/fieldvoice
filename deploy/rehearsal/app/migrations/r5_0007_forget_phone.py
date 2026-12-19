import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = [("rehearsal", "0006_phone_optional")]
    operations = [
        RemoveFieldFromState("item", "phone"),
    ]
