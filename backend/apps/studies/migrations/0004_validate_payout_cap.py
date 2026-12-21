"""Check existing rows against the payout cap. Takes a lock that still allows reads and writes.

If a row breaks the rule, this fails and the release stops before any traffic moves; the rule
already holds for new writes. Fix the rows, then deploy again. See deploy/RUNBOOK.md.
"""

from django.db import migrations

from apps.common.operations import ValidateCheck


class Migration(migrations.Migration):
    dependencies = [("studies", "0003_payout_cap_not_valid")]

    operations = [ValidateCheck(model_name="study", name="study_payout_at_most_cap")]
