import os
import subprocess
import sys

from rest_framework.permissions import IsAuthenticated
from rest_framework.settings import api_settings


def start_with(**overrides: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        env={**os.environ, **overrides},
        capture_output=True,
        text=True,
        check=False,
    )


def test_development_secrets_are_refused_outside_debug() -> None:
    result = start_with(DJANGO_DEBUG="false", DJANGO_SECRET_KEY="dev-only-not-a-secret")
    assert result.returncode != 0
    assert "Development secrets" in result.stderr


def test_missing_required_setting_stops_startup() -> None:
    result = start_with(DJANGO_SECRET_KEY="")
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY must be set" in result.stderr


def test_endpoints_are_private_by_default() -> None:
    assert [IsAuthenticated] == api_settings.DEFAULT_PERMISSION_CLASSES
