"""BigQuery behind an interface, with a fake that tests and local development use.

PostgreSQL is the source of truth; the warehouse is a copy that can be rebuilt. It never holds
names, phone numbers, transcripts or free text, and knows people only by their analytics key.
"""

import json
from typing import Any, Protocol

import redis
from django.conf import settings


class Warehouse(Protocol):
    dataset: str

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]: ...

    def upsert(self, table: str, rows: list[dict[str, Any]], key: list[str], job: str) -> None:
        """Insert or replace rows by key. Running the same job twice changes nothing."""

    def delete_where(self, table: str, column: str, value: str) -> None: ...

    def count_where(self, table: str, column: str, value: str) -> int: ...

    def keys(self, table: str, column: str, since_days: int) -> set[str]: ...


class FakeWarehouse:
    """Tables live in Redis, so the API, workers and tests all see the same copy."""

    def __init__(self, dataset: str = "fieldvoice") -> None:
        self.dataset = dataset
        self.statements: list[str] = []
        self.ledger: dict[str, str] = {}
        self.fail_on: str | None = None
        self.unavailable = False

    def _redis(self) -> redis.Redis:
        if self.unavailable:
            raise ConnectionError("warehouse unavailable")
        return redis.Redis.from_url(settings.REDIS_URL)

    def _table(self, table: str) -> str:
        return f"fakewarehouse:{self.dataset}:{table}"

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if self.unavailable or (self.fail_on and self.fail_on in sql):
            raise RuntimeError("warehouse unavailable")
        self.statements.append(sql)
        if sql.startswith("SELECT name, checksum FROM"):
            return [{"name": n, "checksum": c} for n, c in self.ledger.items()]
        if sql.startswith("INSERT INTO") and params:
            self.ledger[params["name"]] = params["checksum"]
        return []

    def upsert(self, table: str, rows: list[dict[str, Any]], key: list[str], job: str) -> None:
        values: dict[Any, Any] = {
            "|".join(str(r[k]) for k in key): json.dumps(r, default=str) for r in rows
        }
        if values:
            self._redis().hset(self._table(table), mapping=values)

    def rows(self, table: str) -> list[dict[str, Any]]:
        raw = self._redis().hvals(self._table(table))
        return [json.loads(v) for v in raw]

    def delete_where(self, table: str, column: str, value: str) -> None:
        client = self._redis()
        for field, raw in client.hgetall(self._table(table)).items():
            if json.loads(raw).get(column) == value:
                client.hdel(self._table(table), field)

    def count_where(self, table: str, column: str, value: str) -> int:
        return sum(1 for row in self.rows(table) if row.get(column) == value)

    def keys(self, table: str, column: str, since_days: int) -> set[str]:
        return {str(row[column]) for row in self.rows(table)}


class BigQueryWarehouse:
    """Loads with fixed job ids, then MERGE: a repeated job is recognised, not run again."""

    def __init__(self, project: str, dataset: str, location: str) -> None:
        from google.cloud import bigquery

        self._bigquery = bigquery
        self.client = bigquery.Client(project=project, location=location)
        self.dataset = f"{project}.{dataset}"

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        config = self._bigquery.QueryJobConfig(
            query_parameters=[
                self._bigquery.ScalarQueryParameter(name, "STRING", value)
                for name, value in (params or {}).items()
            ]
        )
        rows = self.client.query(sql, job_config=config, timeout=60).result(timeout=300)
        return [dict(row.items()) for row in rows]

    def _run_once(self, job_id: str, start: Any) -> None:
        from google.api_core.exceptions import Conflict

        try:
            job = start(job_id)
        except Conflict:
            job = self.client.get_job(job_id)  # the same job ran before: wait for its result
        job.result(timeout=300)

    def upsert(self, table: str, rows: list[dict[str, Any]], key: list[str], job: str) -> None:
        if not rows:
            return
        target = f"{self.dataset}.{table}"
        # One staging table per job, so concurrent jobs never overwrite each other's rows.
        staging = f"{self.dataset}._stage_{table}_{job.replace('-', '_')}"
        config = self._bigquery.LoadJobConfig(
            schema=self.client.get_table(target).schema,
            write_disposition="WRITE_TRUNCATE",
        )
        self._run_once(
            f"fv_load_{table}_{job}",
            lambda job_id: self.client.load_table_from_json(
                rows, staging, job_config=config, job_id=job_id
            ),
        )
        columns = list(rows[0])
        on = " AND ".join(f"t.{k} = s.{k}" for k in key)
        update = ", ".join(f"{c} = s.{c}" for c in columns if c not in key)
        names = ", ".join(columns)
        # Names come from code, never from a request.
        sql = (
            f"MERGE `{target}` t USING `{staging}` s ON {on} "  # noqa: S608
            f"WHEN MATCHED THEN UPDATE SET {update} "
            f"WHEN NOT MATCHED THEN INSERT ({names}) VALUES ({names})"
        )
        self._run_once(
            f"fv_merge_{table}_{job}",
            lambda job_id: self.client.query(sql, job_id=job_id),
        )
        self.client.delete_table(staging, not_found_ok=True)

    def delete_where(self, table: str, column: str, value: str) -> None:
        self.execute(
            f"DELETE FROM `{self.dataset}.{table}` WHERE {column} = @value",  # noqa: S608
            {"value": value},
        )

    def count_where(self, table: str, column: str, value: str) -> int:
        rows = self.execute(
            f"SELECT COUNT(*) AS n FROM `{self.dataset}.{table}` WHERE {column} = @value",  # noqa: S608
            {"value": value},
        )
        return int(rows[0]["n"])

    def keys(self, table: str, column: str, since_days: int) -> set[str]:
        rows = self.execute(
            f"SELECT DISTINCT {column} AS k FROM `{self.dataset}.{table}` "  # noqa: S608
            "WHERE exported_at >= "
            f"TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {int(since_days)} DAY)"
        )
        return {str(row["k"]) for row in rows}


_fake = FakeWarehouse()


def get_warehouse() -> Warehouse | None:
    """None when no warehouse is configured: exports and migrations then wait."""
    match settings.WAREHOUSE_BACKEND:
        case "bigquery":
            return BigQueryWarehouse(
                settings.BIGQUERY_PROJECT, settings.BIGQUERY_DATASET, settings.BIGQUERY_LOCATION
            )
        case "fake":
            return _fake
        case _:
            return None
