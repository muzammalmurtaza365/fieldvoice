"""Numbered BigQuery migrations in backend/warehouse/migrations. See PLAN.md section 12.

Each file holds one statement, because BigQuery cannot roll back a group of DDL statements, and
must be safe to run again, because the ledger row is written after the statement.
Write `{dataset}` before every table name.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sqlglot
from django.conf import settings
from django.db import connection
from sqlglot import exp

from apps.warehouse.client import Warehouse

LEDGER = "_schema_migrations"
NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
CONTRACT = re.compile(r"^--\s*contract:\s*\S", re.MULTILINE)
LOCK_KEY = 7_201_002


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()

    def rendered(self, dataset: str) -> str:
        return self.sql.replace("{dataset}", f"`{dataset}`")


def load(directory: Path | None = None) -> list[Migration]:
    folder = directory or Path(settings.BASE_DIR) / "warehouse" / "migrations"
    return [Migration(path.name, path.read_text()) for path in sorted(folder.glob("*.sql"))]


def _destructive(statement: Any) -> str | None:
    if isinstance(statement, exp.Drop):
        return "drops an object"
    if isinstance(statement, (exp.Delete, exp.Update, exp.Insert, exp.Merge, exp.TruncateTable)):
        return "changes data; use a backfill job instead"
    if (
        isinstance(statement, exp.Create)
        and statement.args.get("replace")
        and str(statement.args.get("kind", "")).upper() != "VIEW"
    ):
        return "replaces a table and its data"
    if isinstance(statement, exp.Alter):
        for action in statement.args.get("actions") or []:
            if isinstance(action, (exp.Drop, exp.RenameColumn, exp.AlterRename)):
                return "drops or renames"
    return None


def problems(migration: Migration) -> list[str]:
    found = []
    if not NAME.match(migration.name):
        found.append("name must look like 0001_add_answers.sql")
    if "{dataset}" not in migration.sql:
        found.append("write {dataset}. before table names")
    try:
        statements = [s for s in sqlglot.parse(migration.rendered("d"), read="bigquery") if s]
    except sqlglot.errors.ParseError as error:
        return [*found, f"does not parse: {str(error).splitlines()[0]}"]
    if len(statements) != 1:
        return [*found, "must hold exactly one statement"]
    statement = statements[0]
    reason = _destructive(statement)
    if reason and not CONTRACT.search(migration.sql):
        found.append(f"{reason}; needs a '-- contract: <reason>' line and its own release")
    create = isinstance(statement, exp.Create)
    if create and not statement.args.get("replace") and not statement.args.get("exists"):
        found.append("use CREATE ... IF NOT EXISTS so it can run again")
    if isinstance(statement, exp.Alter):
        for action in statement.args.get("actions") or []:
            if isinstance(action, exp.ColumnDef) and not action.args.get("exists"):
                found.append("use ADD COLUMN IF NOT EXISTS so it can run again")
            if isinstance(action, exp.ColumnDef) and action.find(exp.NotNullColumnConstraint):
                found.append("new columns must be nullable: BigQuery cannot fill old rows")
    return found


def all_problems(migrations: list[Migration]) -> list[str]:
    return [f"{m.name}: {p}" for m in migrations for p in problems(m)]


class ChecksumMismatch(Exception):
    pass


def apply(warehouse: Warehouse, migrations: list[Migration]) -> list[str]:
    """Apply what is missing. Returns the names applied."""
    if errors := all_problems(migrations):
        raise ValueError("\n".join(errors))
    with connection.cursor() as cursor:
        # BigQuery has no locks, so two deploys use PostgreSQL's.
        cursor.execute("SELECT pg_advisory_lock(%s)", [LOCK_KEY])
    try:
        ledger_table = f"`{warehouse.dataset}`.{LEDGER}"
        warehouse.execute(
            f"CREATE TABLE IF NOT EXISTS {ledger_table} "
            "(name STRING NOT NULL, checksum STRING NOT NULL, applied_at TIMESTAMP NOT NULL)"
        )
        done = {
            row["name"]: row["checksum"]
            # The table name comes from settings, never from a request.
            for row in warehouse.execute(f"SELECT name, checksum FROM {ledger_table}")  # noqa: S608
        }
        applied = []
        for migration in migrations:
            if migration.name in done:
                if done[migration.name] != migration.checksum:
                    raise ChecksumMismatch(f"{migration.name} changed after it was applied")
                continue
            warehouse.execute(migration.rendered(warehouse.dataset))
            warehouse.execute(
                f"INSERT INTO {ledger_table} (name, checksum, applied_at) "  # noqa: S608
                "VALUES (@name, @checksum, CURRENT_TIMESTAMP())",
                {"name": migration.name, "checksum": migration.checksum},
            )
            applied.append(migration.name)
        return applied
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])
