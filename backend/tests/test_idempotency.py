import threading

import pytest
from django.db import connection
from rest_framework.test import APIClient

from apps.accounts.models import Membership, Organization, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(db):  # type: ignore[no-untyped-def]
    client = APIClient()
    client.force_authenticate(User.objects.create_user("ada@example.com", "a-long-password"))
    return client


def create(client: APIClient, key: str | None, name: str = "Acme"):  # type: ignore[no-untyped-def]
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/api/v1/orgs", {"name": name}, format="json", headers=headers)


def test_key_is_required(client: APIClient) -> None:
    assert create(client, None).status_code == 400
    assert Organization.objects.count() == 0


def test_same_key_and_body_replays_the_first_response(client: APIClient) -> None:
    first = create(client, "key-00000001")
    second = create(client, "key-00000001")
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert second.headers["Idempotent-Replayed"] == "true"
    assert Organization.objects.count() == 1


def test_same_key_with_a_different_body_is_rejected(client: APIClient) -> None:
    create(client, "key-00000002")
    assert create(client, "key-00000002", name="Other").status_code == 422
    assert Organization.objects.count() == 1


def test_a_failed_request_saves_nothing_and_can_be_retried(client: APIClient) -> None:
    assert create(client, "key-00000003", name="").status_code == 400
    assert create(client, "key-00000003", name="Fixed").status_code == 201


def test_keys_of_different_users_do_not_collide(client: APIClient) -> None:
    other = APIClient()
    other.force_authenticate(User.objects.create_user("bob@example.com", "a-long-password"))
    assert create(client, "key-00000004").status_code == 201
    assert create(other, "key-00000004").status_code == 201
    assert Organization.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_twenty_parallel_requests_with_one_key_create_one_row() -> None:
    """The phase 1 gate."""
    user = User.objects.create_user("race@example.com", "a-long-password")
    results: list[int] = []
    start = threading.Barrier(20)

    def send() -> None:
        client = APIClient()
        client.force_authenticate(user)
        start.wait()
        try:
            results.append(create(client, "same-key-for-all").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=send) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert Organization.objects.count() == 1
    assert Membership.objects.count() == 1
    assert set(results) <= {201, 409}
    assert results.count(201) >= 1
