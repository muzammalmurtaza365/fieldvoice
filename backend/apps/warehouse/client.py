"""BigQuery behind an interface, with a fake that tests and local development use."""

from typing import Any, Protocol

from django.conf import settings


class Warehouse(Protocol):
    dataset: str

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]: ...


class FakeWarehouse:
    """Records statements and keeps the migration ledger in memory."""

    def __init__(self, dataset: str = "fieldvoice") -> None:
        self.dataset = dataset
        self.statements: list[str] = []
        self.ledger: dict[str, str] = {}
        self.fail_on: str | None = None

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("warehouse unavailable")
        self.statements.append(sql)
        if sql.startswith("SELECT name, checksum FROM"):
            return [{"name": n, "checksum": c} for n, c in self.ledger.items()]
        if sql.startswith("INSERT INTO") and params:
            self.ledger[params["name"]] = params["checksum"]
        return []


class BigQueryWarehouse:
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
