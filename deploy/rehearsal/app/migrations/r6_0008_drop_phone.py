import uuid

from django.db import migrations, models
from django.db.models import Q

from apps.common.operations import DropColumn, RemoveFieldFromState


class Migration(migrations.Migration):
    dependencies = [("rehearsal", "0007_forget_phone")]
    operations = [
        DropColumn("rehearsal_item", "phone", removed_from_state_by="0007_forget_phone"),
    ]
