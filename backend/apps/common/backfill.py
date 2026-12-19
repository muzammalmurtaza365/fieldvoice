"""Move data in small batches while the app is serving traffic.

`pending` must select every row whose new value is missing OR out of date. Checking only for
missing values is a trap: after a rollback, the old release updates the old column alone, and the
new column is left holding a stale value that looks finished.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.db import connection
from django.db.models import QuerySet

from apps.common.operations import RETIRED


class SourceRetired(Exception):
    """The old column is out of date, so copying from it would destroy newer values."""


@dataclass(frozen=True)
class Backfill:
    pending: Callable[[], QuerySet[Any]]
    values: dict[str, Any]
    # The table and column the values come from.
    source: tuple[str, str]
    # Set to True in the release that starts reading the new column. Deploys then refuse to
    # switch traffic until no rows are pending.
    required: bool = False

    def source_is_retired(self) -> bool:
        """True once a release that no longer writes the source column has been deployed.

        From then on the new column is the truth. After a rollback, copying from the source
        would overwrite newer values with old ones.
        """
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT col_description(attrelid, attnum) FROM pg_attribute "
                "WHERE attrelid = %s::regclass AND attname = %s",
                [connection.ops.quote_name(self.source[0]), self.source[1]],
            )
            row = cursor.fetchone()
        return row is None or row[0] == RETIRED

    def is_finished(self) -> bool:
        return self.source_is_retired() or not self.pending().exists()

    def run(self, batch_size: int = 1000, pause: float = 0.02) -> int:
        """Safe to stop and start again: finished rows are no longer pending."""
        if self.source_is_retired():
            raise SourceRetired
        total = 0
        last = None
        while True:
            rows = self.pending().order_by("pk")
            if last is not None:
                rows = rows.filter(pk__gt=last)
            keys = list(rows.values_list("pk", flat=True)[:batch_size])
            if not keys:
                return total
            # Filtering on pending() again keeps a newer value written since the SELECT.
            total += self.pending().filter(pk__in=keys).update(**self.values)
            last = keys[-1]
            time.sleep(pause)


BACKFILLS: dict[str, Backfill] = {}
