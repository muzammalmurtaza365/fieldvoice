from io import StringIO
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import connection, migrations, models
from django.db.migrations.migration import Migration
from django.db.migrations.state import ModelState, ProjectState

from apps.accounts.models import User
from apps.common.backfill import BACKFILLS, Backfill, SourceRetired
from apps.common.operations import RETIRED, DropColumn, RemoveFieldFromState
from apps.common.release_safety import (
    OtherReleaseIsNewer,
    incompatibilities,
    migration_errors,
    release_migrations,
)


def errors_for(*operations: Any, earlier: dict[str, Migration] | None = None) -> list[str]:
    state = ProjectState()
    state.add_model(
        ModelState(
            "shop",
            "Item",
            [
                ("id", models.AutoField(primary_key=True)),
                ("required", models.TextField()),
                ("optional", models.TextField(null=True)),
            ],
        )
    )
    migration = Migration("0009_test", "shop")
    migration.operations = list(operations)
    return migration_errors(migration, state, earlier or {})


@pytest.mark.parametrize(
    "operation",
    [
        migrations.AddField("item", "new", models.TextField()),
        migrations.AddField("item", "new", models.TextField(default="x")),
        migrations.AlterField("item", "optional", models.TextField()),
        migrations.RemoveField("item", "optional"),
        migrations.RenameField("item", "optional", "other"),
        migrations.RenameModel("Item", "Thing"),
        migrations.DeleteModel("Item"),
        migrations.RunPython(migrations.RunPython.noop),
        migrations.RunSQL("SELECT 1"),
        migrations.SeparateDatabaseAndState(),
        RemoveFieldFromState("item", "required"),
        DropColumn("shop_item", "optional", "0008_missing"),
    ],
    ids=lambda operation: type(operation).__name__,
)
def test_unsafe_operations_are_rejected(operation: Any) -> None:
    assert len(errors_for(operation)) == 1


def test_safe_operations_are_accepted() -> None:
    forget = Migration("0008_forget", "shop")
    forget.operations = [RemoveFieldFromState("item", "old")]
    assert not errors_for(
        migrations.AddField("item", "a", models.TextField(null=True)),
        migrations.AddField("item", "b", models.TextField(db_default="x")),
        migrations.AlterField("item", "required", models.TextField(null=True)),
        RemoveFieldFromState("item", "optional"),
        DropColumn("shop_item", "old", "0008_forget"),
        earlier={"0008_forget": forget},
    )


def test_this_projects_migrations_are_safe() -> None:
    call_command("check_migrations", stdout=StringIO())


def test_a_newer_release_is_recognised() -> None:
    assert incompatibilities(release_migrations()) == []
    with pytest.raises(OtherReleaseIsNewer, match=r"accounts\.9999_future"):
        incompatibilities(release_migrations() | {"accounts.9999_future"})


@pytest.mark.django_db
def test_backfill_fixes_stale_rows_and_can_run_again(monkeypatch: pytest.MonkeyPatch) -> None:
    User.objects.bulk_create([User(email=f"u{i}@example.com", password="old") for i in range(25)])
    backfill = Backfill(
        pending=lambda: User.objects.exclude(password=models.F("email")),
        values={"password": models.F("email")},
        source=("accounts_user", "email"),
        required=True,
    )
    monkeypatch.setitem(BACKFILLS, "example", backfill)
    with pytest.raises(CommandError, match="example"):
        call_command("backfill", "--check")
    assert backfill.run(batch_size=10, pause=0) == 25
    assert backfill.run(batch_size=10, pause=0) == 0
    call_command("backfill", "--check", stdout=StringIO())


@pytest.mark.django_db
def test_backfill_never_copies_from_a_retired_column() -> None:
    User.objects.bulk_create([User(email="a@example.com", password="newer value")])
    backfill = Backfill(
        pending=lambda: User.objects.exclude(password=models.F("email")),
        values={"password": models.F("email")},
        source=("accounts_user", "email"),
        required=True,
    )
    with connection.cursor() as cursor:
        cursor.execute(f"COMMENT ON COLUMN accounts_user.email IS '{RETIRED}'")
    assert backfill.is_finished()
    with pytest.raises(SourceRetired):
        backfill.run(pause=0)
    assert User.objects.get().password == "newer value"
