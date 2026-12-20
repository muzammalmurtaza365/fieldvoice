import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.common.crypto import decrypt
from apps.participants.models import ContactPoint, Participant, Suppression
from apps.participants.services import contact_index

pytestmark = pytest.mark.django_db
CSV = (
    "name,phone,email\n"
    "Ada,(202) 555-0143,ada@example.com\n"
    "Bob,not a phone,\n"
    "Ada again,+1 202 555 0143,\n"
    "Cy,,cy@example.com\n"
    "Dee,+12025550199,\n"
)


def upload(client, study, text: str, key: str):  # type: ignore[no-untyped-def]
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/participants/import"
    data = {"file": SimpleUploadedFile("people.csv", text.encode(), "text/csv")}
    return client.post(url, data, format="multipart", headers={"Idempotency-Key": key})


def test_import_reports_every_row_it_did_not_import(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, _ = live_study
    Suppression.objects.create(
        organization=None, value_index=contact_index("phone", "+12025550199"), reason="test"
    )
    response = upload(client, study, CSV, "import-0001")
    assert response.status_code == 201
    body = response.json()
    assert (body["created"], body["invited"]) == (2, 2)
    assert body["skipped"] == [
        {"line": 3, "reason": "not a phone number"},
        {"line": 4, "reason": "repeats an earlier row"},
        {"line": 6, "reason": "asked not to be contacted"},
    ]


def test_contact_details_are_encrypted_and_deduplicated(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, _ = live_study
    upload(client, study, CSV, "import-0002")
    phones = ContactPoint.objects.filter(organization=client.organization, kind="phone")
    phone = next(p for p in phones if decrypt(p.value_encrypted) == "+12025550143")
    assert "555" not in phone.value_encrypted
    again = upload(client, study, "phone\n2025550143\n", "import-0003").json()
    assert (again["created"], again["already_known"], again["invited"]) == (0, 1, 0)
    assert Participant.objects.filter(organization=client.organization).count() == 3


def test_list_shows_links_and_status(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, _ = live_study
    upload(client, study, CSV, "import-0004")
    rows = client.get(
        f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/participants"
    ).json()
    assert {row["name"] for row in rows} == {"Ada", "Cy", "Dee"}
    assert all("/i/" in row["link"] and row["status"] == "invited" for row in rows)


def test_a_bad_file_is_rejected_with_a_reason(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, _ = live_study
    response = upload(client, study, "first,last\nA,B\n", "import-0005")
    assert response.status_code == 400
    assert "phone or email" in str(response.json())
