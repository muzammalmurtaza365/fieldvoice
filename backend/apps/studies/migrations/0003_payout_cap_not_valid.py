"""Add the payout cap without scanning the table.

NOT VALID applies the rule to new writes at once and takes only a brief lock. Existing rows are
checked by 0004, in its own step, which does not block writes while it scans.
"""

from django.db import migrations, models

from apps.common.operations import AddCheckNotValid


class Migration(migrations.Migration):
    dependencies = [("studies", "0002_memory_and_payout_settings")]

    operations = [
        AddCheckNotValid(
            model_name="study",
            constraint=models.CheckConstraint(
                condition=models.Q(payout_amount_minor__lte=10000),
                name="study_payout_at_most_cap",
            ),
        ),
    ]
