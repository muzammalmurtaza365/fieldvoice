from unittest.mock import patch

import pytest
from django.conf import settings
from django.db import OperationalError
from django.test import Client


def test_healthz_needs_no_database(client: Client) -> None:
    # Without the django_db mark, pytest-django fails any database access.
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"version": settings.APP_VERSION}


@pytest.mark.django_db
def test_readyz_checks_real_dependencies(client: Client) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "ready": True,
        "version": settings.APP_VERSION,
        "database": True,
        "redis": True,
    }


def test_readyz_reports_database_failure_without_details(client: Client) -> None:
    with patch(
        "apps.common.health.connection.cursor", side_effect=OperationalError("host=secret-host")
    ):
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["database"] is False
    assert response.json()["redis"] is True
    assert "secret-host" not in response.content.decode()


@pytest.mark.django_db
def test_readyz_reports_redis_failure(client: Client) -> None:
    with patch.object(settings, "REDIS_URL", "redis://127.0.0.1:1/0"):
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["redis"] is False
    assert response.json()["database"] is True
