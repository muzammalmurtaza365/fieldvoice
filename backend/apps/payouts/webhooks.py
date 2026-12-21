"""Payout provider webhooks: verify, store once, then act. See PLAN.md section 6.

Signature: "X-Payout-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of '<t>.<raw body>'>".
Old timestamps are refused, so a captured request cannot be replayed later.
"""

import hashlib
import hmac
import json
import time
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.payouts import services
from apps.payouts.models import Payout, WebhookEvent
from apps.payouts.providers import ProviderUnavailable, get_provider

TOLERANCE_SECONDS = 300


def sign(body: bytes, secret: str, at: int | None = None) -> str:
    at = at or int(time.time())
    digest = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={at},v1={digest}"


def verified(body: bytes, header: str, secret: str) -> bool:
    try:
        parts = dict(item.split("=", 1) for item in header.split(","))
        at = int(parts["t"])
    except KeyError, ValueError:
        return False
    if abs(time.time() - at) > TOLERANCE_SECONDS or not secret:
        return False
    return hmac.compare_digest(sign(body, secret, at), header)


class WebhookResultSerializer(serializers.Serializer[dict[str, Any]]):
    received = serializers.BooleanField()
    duplicate = serializers.BooleanField()


class PayoutWebhookView(GenericAPIView[Any]):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    serializer_class = WebhookResultSerializer

    @extend_schema(operation_id="payout_webhook", request=None)
    def post(self, request: Request) -> Response:
        body = request.body
        if not verified(
            body, request.headers.get("X-Payout-Signature", ""), settings.PAYOUT_WEBHOOK_SECRET
        ):
            return Response({"detail": "Bad signature."}, status=401)
        try:
            event = json.loads(body)
            event_id, kind = str(event["id"])[:100], str(event["type"])[:50]
            reference = str(event["data"]["reference"])[:60]
        except ValueError, KeyError, TypeError:
            return Response({"detail": "Expected id, type and data.reference."}, status=400)
        provider = get_provider()
        try:
            with transaction.atomic():
                stored = WebhookEvent.objects.create(
                    provider=provider.name, event_id=event_id, kind=kind, reference=reference
                )
        except IntegrityError:
            return Response({"received": True, "duplicate": True})
        payout = Payout.unscoped.filter(reference=reference).first()
        if payout is not None:
            # The event says something changed; the provider's own record says what.
            try:
                found = provider.lookup(reference)
            except ProviderUnavailable:
                found = None  # sync() picks it up later
            if found is not None:
                services._apply(payout.id, found)
                WebhookEvent.objects.filter(id=stored.id).update(matched=True)
        return Response({"received": True, "duplicate": False})
