"""Sign-up, sign-in and sign-out, using Django sessions with CSRF protection."""

from typing import Any, cast

from django.contrib.auth import authenticate, login, logout, password_validation
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Membership, Organization, User


class AuthThrottle(AnonRateThrottle):
    rate = "20/minute"


class MeOrganizationSerializer(serializers.Serializer[dict[str, Any]]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    role = serializers.CharField()


class MeSerializer(serializers.Serializer[dict[str, Any]]):
    email = serializers.EmailField()
    organizations = MeOrganizationSerializer(many=True)


class SignUpSerializer(serializers.Serializer[dict[str, Any]]):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    organization = serializers.CharField(max_length=200)

    def validate_email(self, value: str) -> str:
        value = value.strip().lower()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate_password(self, value: str) -> str:
        password_validation.validate_password(value)
        return value


class SignInSerializer(serializers.Serializer[dict[str, Any]]):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


def me(user: User) -> dict[str, Any]:
    memberships = Membership.objects.filter(user=user).select_related("organization")
    return {
        "email": user.email,
        "organizations": [
            {"id": str(m.organization.id), "name": m.organization.name, "role": m.role}
            for m in memberships.order_by("organization__name")
        ],
    }


class CsrfView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(operation_id="auth_csrf", responses={204: None})
    def get(self, request: Request) -> Response:
        """Sets the CSRF cookie that the web app sends back in X-CSRFToken."""
        get_token(request._request)
        return Response(status=204)


class MeView(APIView):
    @extend_schema(operation_id="auth_me", responses=MeSerializer)
    def get(self, request: Request) -> Response:
        return Response(me(cast(User, request.user)))


# DRF checks CSRF only for signed-in users. These two run before sign-in, so check here too,
# or another site could sign a visitor into an account it controls.
@method_decorator(csrf_protect, name="dispatch")
class SignUpView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (AuthThrottle,)

    @extend_schema(
        operation_id="auth_sign_up", request=SignUpSerializer, responses={201: MeSerializer}
    )
    def post(self, request: Request) -> Response:
        serializer = SignUpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            user = User.objects.create_user(data["email"], data["password"])
            organization = Organization.objects.create(name=data["organization"])
            Membership.objects.create(organization=organization, user=user, role="owner")
        login(request._request, user)
        return Response(me(user), status=201)


@method_decorator(csrf_protect, name="dispatch")
class SignInView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (AuthThrottle,)

    @extend_schema(operation_id="auth_sign_in", request=SignInSerializer, responses=MeSerializer)
    def post(self, request: Request) -> Response:
        serializer = SignInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request._request,
            username=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        if user is None:
            return Response({"detail": "Email or password is wrong."}, status=400)
        login(request._request, user)
        return Response(me(user))


class SignOutView(APIView):
    @extend_schema(operation_id="auth_sign_out", request=None, responses={204: None})
    def post(self, request: Request) -> Response:
        logout(request._request)
        return Response(status=204)
