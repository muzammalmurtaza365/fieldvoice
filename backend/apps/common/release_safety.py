"""Rules that keep the previous release working while, and after, a migration runs."""

from functools import cache
from pathlib import Path
from typing import Any

from django.apps import apps
from django.db import migrations
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.migration import Migration
from django.db.migrations.state import ProjectState
from django.db.models import NOT_PROVIDED, Field

from apps.common.operations import DropColumn, RemoveFieldFromState

BANNED: dict[type, str] = {
    migrations.RemoveField: "use RemoveFieldFromState now and DropColumn in a later release",
    migrations.DeleteModel: "the running release still uses the table",
    migrations.RenameField: "add a new field, write both, backfill, then switch reads",
    migrations.RenameModel: "add a new model instead",
    migrations.AlterModelTable: "the running release still uses the old table name",
    migrations.RunPython: "move data with a Backfill, which is batched and can be resumed",
    migrations.RunSQL: "raw SQL runs without a lock timeout",
}


def _survives_omission(field: Field[Any, Any]) -> bool:
    """True if an INSERT that does not mention the column still succeeds."""
    return bool(
        field.null or field.many_to_many or getattr(field, "db_default", None) is not NOT_PROVIDED
    )


def _field(state: ProjectState, app: str, model: str, name: str) -> Field[Any, Any]:
    field: Field[Any, Any] = state.models[app, model.lower()].fields[name]
    return field


def migration_errors(
    migration: Migration,
    state: ProjectState,
    earlier: dict[str, Migration],
) -> list[str]:
    """Check one migration. `state` is the schema before it; `earlier` is its app's older ones.

    Make a new app's migration on its own (`makemigrations <app>`), so every table is created
    whole; split migrations add required columns, which is rejected here and at runtime.
    """
    errors = []
    app = migration.app_label
    for operation in migration.operations:
        problem = None
        if isinstance(operation, RemoveFieldFromState):
            field = _field(state, app, operation.model_name, operation.name)
            if not _survives_omission(field):
                problem = (
                    f"{operation.name} must be nullable or have a db_default first, "
                    "or every insert by the new release fails"
                )
        elif isinstance(operation, DropColumn):
            source = earlier.get(operation.removed_from_state_by)
            if source is None or not any(
                isinstance(op, RemoveFieldFromState) for op in source.operations
            ):
                problem = "removed_from_state_by must name an earlier RemoveFieldFromState"
        elif type(operation) is migrations.SeparateDatabaseAndState:
            problem = "use RemoveFieldFromState or DropColumn"
        elif type(operation) in BANNED:
            problem = BANNED[type(operation)]
        elif isinstance(operation, migrations.AddField):
            if not _survives_omission(operation.field):
                problem = f"{operation.name} needs db_default or null=True"
        elif isinstance(operation, migrations.AlterField):
            old = _field(state, app, operation.model_name, operation.name)
            if _survives_omission(old) and not _survives_omission(operation.field):
                problem = f"{operation.name} becomes required; keep a db_default"
        if problem:
            errors.append(f"{app}.{migration.name}: {type(operation).__name__}: {problem}")
        operation.state_forwards(app, state)
    return errors


@cache
def _loader() -> MigrationLoader:
    return MigrationLoader(None)


def _own_apps() -> set[str]:
    return {c.label for c in apps.get_app_configs() if "site-packages" not in Path(c.path).parts}


def all_migration_errors() -> list[str]:
    loader = _loader()
    errors = []
    for (app, name), migration in sorted(loader.disk_migrations.items()):
        if app in _own_apps():
            state = loader.project_state((app, name), at_end=False)
            earlier = {
                n: m for (a, n), m in loader.disk_migrations.items() if a == app and n < name
            }
            errors += migration_errors(migration, state, earlier)
    return errors


def release_migrations() -> set[str]:
    return {f"{app}.{name}" for app, name in _loader().disk_migrations}


class OtherReleaseIsNewer(Exception):
    pass


def _last_change(app: str, before: str, model: str, field: str) -> str | None:
    """The migration that last altered a field, which is when it became safe to leave out."""
    names = sorted(name for (a, name) in _loader().disk_migrations if a == app and name < before)
    for name in reversed(names):
        for operation in _loader().disk_migrations[app, name].operations:
            if (
                isinstance(operation, migrations.AlterField)
                and operation.model_name_lower == model.lower()
                and operation.name_lower == field.lower()
            ):
                return name
    return None


def incompatibilities(other: set[str]) -> list[str]:
    """Reasons why `other`, an older release, cannot share the database with this one."""
    if extra := other - release_migrations():
        raise OtherReleaseIsNewer(", ".join(sorted(extra)))
    problems = []
    for (app, name), migration in sorted(_loader().disk_migrations.items()):
        for operation in migration.operations:
            needed = None
            if isinstance(operation, DropColumn):
                needed = operation.removed_from_state_by
                what = f"drops {operation.table}.{operation.column}"
            elif isinstance(operation, RemoveFieldFromState):
                needed = _last_change(app, name, operation.model_name, operation.name)
                what = f"stops writing {operation.model_name}.{operation.name}"
            if needed and f"{app}.{needed}" not in other:
                problems.append(f"{app}.{name} {what}, which releases before {needed} still use")
    return problems
