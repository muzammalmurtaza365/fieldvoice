from pathlib import Path

import pytest

from apps.warehouse import migrations
from apps.warehouse.client import FakeWarehouse
from apps.warehouse.migrations import ChecksumMismatch, Migration


def problems(sql: str, name: str = "0002_change.sql") -> list[str]:
    return migrations.problems(Migration(name, sql))


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE IF NOT EXISTS {dataset}.answers (id STRING)",
        "ALTER TABLE {dataset}.answers ADD COLUMN IF NOT EXISTS score INT64",
        "CREATE OR REPLACE VIEW {dataset}.v1_answers AS SELECT id FROM {dataset}.answers",
        "-- contract: unused since release 12\nDROP TABLE IF EXISTS {dataset}.old",
    ],
)
def test_safe_statements_pass(sql: str) -> None:
    assert problems(sql) == []


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE {dataset}.answers (id STRING)",
        "CREATE OR REPLACE TABLE {dataset}.answers (id STRING)",
        "ALTER TABLE {dataset}.answers ADD COLUMN score INT64",
        "ALTER TABLE {dataset}.answers ADD COLUMN IF NOT EXISTS score INT64 NOT NULL",
        "ALTER TABLE {dataset}.answers DROP COLUMN score",
        "ALTER TABLE {dataset}.answers RENAME COLUMN a TO b",
        "DROP TABLE {dataset}.answers",
        "DELETE FROM {dataset}.answers WHERE true",
        "CREATE TABLE IF NOT EXISTS answers (id STRING)",
        "CREATE TABLE IF NOT EXISTS {dataset}.a (id STRING);"
        " CREATE TABLE IF NOT EXISTS {dataset}.b (id STRING)",
    ],
)
def test_unsafe_statements_are_rejected(sql: str) -> None:
    assert problems(sql)


def test_project_migrations_are_safe() -> None:
    assert migrations.all_problems(migrations.load()) == []


@pytest.mark.django_db
def test_apply_once_and_detect_edits(tmp_path: Path) -> None:
    (tmp_path / "0001_a.sql").write_text("CREATE TABLE IF NOT EXISTS {dataset}.a (id STRING)")
    warehouse = FakeWarehouse("proj.ds")
    assert migrations.apply(warehouse, migrations.load(tmp_path)) == ["0001_a.sql"]
    assert migrations.apply(warehouse, migrations.load(tmp_path)) == []
    assert "CREATE TABLE IF NOT EXISTS `proj.ds`.a (id STRING)" in warehouse.statements
    (tmp_path / "0001_a.sql").write_text("CREATE TABLE IF NOT EXISTS {dataset}.a (id INT64)")
    with pytest.raises(ChecksumMismatch):
        migrations.apply(warehouse, migrations.load(tmp_path))
