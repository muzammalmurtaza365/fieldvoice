from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.health import dependency_status
from apps.common.serializers import HealthSerializer, ReadySerializer


class HealthView(APIView):
    """The process is alive. Checks no dependencies, so an outage does not cause restarts."""

    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(operation_id="healthz", responses=HealthSerializer)
    def get(self, request: Request) -> Response:
        return Response({"version": settings.APP_VERSION})


class ReadyView(APIView):
    """This release can serve traffic."""

    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(operation_id="readyz", responses={200: ReadySerializer, 503: ReadySerializer})
    def get(self, request: Request) -> Response:
        checks = dependency_status()
        ready = all(checks.values())
        return Response(
            {"ready": ready, "version": settings.APP_VERSION, **checks},
            status=200 if ready else 503,
        )
