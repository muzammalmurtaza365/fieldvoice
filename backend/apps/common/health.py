import logging
from collections.abc import Callable

import redis
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)


def _check_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _check_redis() -> None:
    with redis.Redis.from_url(
        settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2
    ) as client:
        client.ping()


def dependency_status() -> dict[str, bool]:
    """Report whether each dependency answers. Details go to the log, not to the caller."""
    checks: dict[str, Callable[[], None]] = {"database": _check_database, "redis": _check_redis}
    result = {}
    for name, check in checks.items():
        try:
            check()
            result[name] = True
        except Exception:
            logger.exception("Readiness check failed: %s", name)
            result[name] = False
    return result
