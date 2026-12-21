"""Migration operations for removing a column in two separate releases.

1. RemoveFieldFromState: Django forgets the field. The column stays, so a rollback still works.
2. DropColumn, in a later release: the column goes. Releases older than step 1 can no longer run.
"""

from typing import Any

from django.db.migrations.operations import AddConstraint, RemoveField, SeparateDatabaseAndState
from django.db.migrations.operations.base import Operation
from django_zero_downtime_migrations.backends.postgres.schema import (
    PGAccessExclusive,
    PGShareUpdateExclusive,
)

# Written on the column itself, because an older release cannot read newer migration files.
RETIRED = "retired: no longer written"


class RemoveFieldFromState(SeparateDatabaseAndState):
    def __init__(self, model_name: str, name: str) -> None:
        self.model_name = model_name
        self.name = name
        super().__init__(state_operations=[RemoveField(model_name, name)])

    def database_forwards(
        self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any
    ) -> None:
        """Mark the column, so no backfill can copy its outdated values over newer ones."""
        model = from_state.apps.get_model(app_label, self.model_name)
        table = schema_editor.quote_name(model._meta.db_table)
        column = schema_editor.quote_name(model._meta.get_field(self.name).column)
        schema_editor.execute(
            PGAccessExclusive(f"COMMENT ON COLUMN {table}.{column} IS '{RETIRED}'")
        )

    def deconstruct(self) -> tuple[str, list[Any], dict[str, Any]]:
        return type(self).__name__, [self.model_name, self.name], {}


class DropColumn(Operation):
    reversible = False

    def __init__(self, table: str, column: str, removed_from_state_by: str) -> None:
        """removed_from_state_by names the migration, such as "0007_forget_phone"."""
        self.table = table
        self.column = column
        self.removed_from_state_by = removed_from_state_by

    def state_forwards(self, app_label: str, state: Any) -> None:
        pass

    def database_forwards(
        self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any
    ) -> None:
        table = schema_editor.quote_name(self.table)
        column = schema_editor.quote_name(self.column)
        # Wrapped so the backend applies its lock timeout; plain SQL would wait without limit.
        schema_editor.execute(
            PGAccessExclusive(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
        )

    def describe(self) -> str:
        return f"Drop column {self.table}.{self.column}"


class AddCheckNotValid(AddConstraint):
    """Release 1 of 2 for a check constraint on a table that already has rows.

    NOT VALID: the rule applies to new writes at once, under a brief lock with a lock timeout,
    and the table is not scanned. Existing rows are checked by ValidateCheck in a later release.
    """

    def database_forwards(
        self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any
    ) -> None:
        model = to_state.apps.get_model(app_label, self.model_name)
        add_not_valid = schema_editor.sql_create_check[0]
        schema_editor.execute(
            add_not_valid
            % {
                "table": schema_editor.quote_name(model._meta.db_table),
                "name": schema_editor.quote_name(self.constraint.name),
                "check": self.constraint._get_check_sql(model, schema_editor),  # type: ignore[attr-defined]
            }
        )


class ValidateCheck(Operation):
    """Release 2 of 2: scan existing rows. The lock it takes still allows reads and writes."""

    reversible = True

    def __init__(self, model_name: str, name: str) -> None:
        self.model_name = model_name
        self.name = name

    def state_forwards(self, app_label: str, state: Any) -> None:
        pass

    def database_forwards(
        self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any
    ) -> None:
        model = to_state.apps.get_model(app_label, self.model_name)
        table = schema_editor.quote_name(model._meta.db_table)
        name = schema_editor.quote_name(self.name)
        schema_editor.execute(
            PGShareUpdateExclusive(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")
        )

    def database_backwards(
        self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any
    ) -> None:
        pass  # a validated constraint stays valid

    def describe(self) -> str:
        return f"Validate constraint {self.name} on {self.model_name}"

    def deconstruct(self) -> tuple[str, list[Any], dict[str, Any]]:
        return type(self).__name__, [self.model_name, self.name], {}
