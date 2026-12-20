"""Idempotency-Key handling for POST endpoints that create something. See PLAN.md section 6."""

import functools
import hashlib
import json
from collections.abc import Callable
from typing import Any

from django.db import OperationalError, connection, transaction
from psycopg import errors
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.common.models import IdempotencyKey

HEADER = "Idempotency-Key"
# How long a second request with the same key waits for the first one to finish.
WAIT = "3s"


def _request_hash(request: Request) -> str:
    try:
        body = json.dumps(request.data, sort_keys=True, default=str)
    except TypeError:
        body = repr(request.data)
    return hashlib.sha256(f"{request.method} {request.path}\n{body}".encode()).hexdigest()


def _error(code: int, message: str) -> Response:
    return Response({"detail": message}, status=code)


def idempotent(scope: Callable[[Any, Request], str]) -> Callable[..., Any]:
    """Wrap a view method. `scope(view, request)` names who owns the key."""

    def decorate(method: Callable[..., Response]) -> Callable[..., Response]:
        @functools.wraps(method)
        def wrapper(view: Any, request: Request, *args: Any, **kwargs: Any) -> Response:
            key = request.headers.get(HEADER, "")
            if not 8 <= len(key) <= 255:
                return _error(400, f"Send a unique {HEADER} header of 8 to 255 characters.")
            owner = scope(view, request)
            digest = _request_hash(request)
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute(f"SET LOCAL lock_timeout = '{WAIT}'")
                        # Waits while another request holding this key is still running.
                        cursor.execute(
                            "INSERT INTO common_idempotencykey "
                            "(id, scope, key, request_hash, status_code, response_body, created_at)"
                            " VALUES (uuidv7(), %s, %s, %s, 0, 'null', now())"
                            " ON CONFLICT (scope, key) DO NOTHING RETURNING id",
                            [owner, key, digest],
                        )
                        claimed = cursor.fetchone()
                        cursor.execute("SET LOCAL lock_timeout TO DEFAULT")
                    if claimed is None:
                        return _replay(owner, key, digest)
                    response = method(view, request, *args, **kwargs)
                    if response.status_code >= 400:
                        # Nothing is saved, so the caller can fix the request and retry.
                        transaction.set_rollback(True)
                        return response
                    IdempotencyKey.objects.filter(id=claimed[0]).update(
                        status_code=response.status_code, response_body=response.data
                    )
                    return response
            except OperationalError as error:
                if isinstance(error.__cause__, errors.LockNotAvailable):
                    return _error(409, "A request with this key is still running. Retry later.")
                raise

        return wrapper

    return decorate


def _replay(owner: str, key: str, digest: str) -> Response:
    saved = IdempotencyKey.objects.get(scope=owner, key=key)
    if saved.request_hash != digest:
        return _error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"This {HEADER} was already used for a different request.",
        )
    response = Response(saved.response_body, status=saved.status_code)
    response["Idempotent-Replayed"] = "true"
    return response
