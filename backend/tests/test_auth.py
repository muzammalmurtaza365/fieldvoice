import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_sign_up_sign_out_sign_in() -> None:
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/v1/auth/csrf")
    csrf = {"X-CSRFToken": client.cookies["csrftoken"].value}
    body = {"email": "Ada@Example.com", "password": "correct horse battery", "organization": "Acme"}
    created = client.post("/api/v1/auth/sign-up", body, format="json", headers=csrf)
    assert created.status_code == 201
    assert created.json()["organizations"][0]["role"] == "owner"
    csrf = {"X-CSRFToken": client.cookies["csrftoken"].value}
    assert client.post("/api/v1/auth/sign-out", headers=csrf).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 403
    client.get("/api/v1/auth/csrf")
    csrf = {"X-CSRFToken": client.cookies["csrftoken"].value}
    wrong = {"email": "ada@example.com", "password": "nope"}
    assert (
        client.post("/api/v1/auth/sign-in", wrong, format="json", headers=csrf).status_code == 400
    )
    right = {"email": "ada@example.com", "password": "correct horse battery"}
    assert (
        client.post("/api/v1/auth/sign-in", right, format="json", headers=csrf).status_code == 200
    )
    assert client.get("/api/v1/auth/me").json()["email"] == "ada@example.com"


def test_requests_without_csrf_are_refused() -> None:
    client = APIClient(enforce_csrf_checks=True)
    body = {"email": "x@example.com", "password": "correct horse battery", "organization": "X"}
    assert client.post("/api/v1/auth/sign-up", body, format="json").status_code == 403


def test_weak_passwords_and_duplicate_accounts_are_refused() -> None:
    client = APIClient()
    weak = {"email": "a@example.com", "password": "password", "organization": "A"}
    assert client.post("/api/v1/auth/sign-up", weak, format="json").status_code == 400
    good = {**weak, "password": "correct horse battery"}
    assert client.post("/api/v1/auth/sign-up", good, format="json").status_code == 201
    APIClient().post("/api/v1/auth/sign-up", good, format="json")
    assert APIClient().post("/api/v1/auth/sign-up", good, format="json").status_code == 400


def test_the_web_app_origin_is_trusted_for_csrf(settings) -> None:  # type: ignore[no-untyped-def]
    from django.test import Client

    client = Client(enforce_csrf_checks=True)
    client.get("/api/v1/auth/csrf")
    token = client.cookies["csrftoken"].value
    response = client.post(
        "/api/v1/auth/sign-in",
        {"email": "nobody@example.com", "password": "wrong-password"},
        content_type="application/json",
        headers={"X-CSRFToken": token, "Origin": settings.PUBLIC_URL},
    )
    # A wrong password, not a CSRF refusal.
    assert response.status_code == 400
    other = client.post(
        "/api/v1/auth/sign-in",
        {"email": "nobody@example.com", "password": "wrong-password"},
        content_type="application/json",
        headers={"X-CSRFToken": token, "Origin": "https://evil.example"},
    )
    assert other.status_code == 403
