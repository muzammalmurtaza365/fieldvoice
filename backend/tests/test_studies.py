import pytest

from apps.studies.models import StudyVersion

pytestmark = pytest.mark.django_db
KEY = {"Idempotency-Key": "key-for-tests-1"}


def test_build_publish_and_edit_without_changing_the_published_version(make_member) -> None:  # type: ignore[no-untyped-def]
    client = make_member()
    base = f"/api/v1/orgs/{client.organization.id}/studies"
    study = client.post(base, {"title": "Commuting", "goal": "travel"}, format="json", headers=KEY)
    assert study.status_code == 201
    url = f"{base}/{study.json()['id']}"
    suggestions = client.post(f"{url}/suggestions", {"count": 3}, format="json").json()
    assert len(suggestions) == 3
    assert client.patch(url, {"draft_questions": suggestions}, format="json").status_code == 200
    published = client.post(f"{url}/publish", headers={"Idempotency-Key": "publish-001"})
    assert published.status_code == 201
    assert published.json()["number"] == 1
    client.patch(
        url, {"draft_questions": [{"text": "A new question?", "kind": "open"}]}, format="json"
    )
    version = StudyVersion.objects.get(organization=client.organization)
    assert len(version.questions) == 3
    with pytest.raises(TypeError):
        version.save()
    with pytest.raises(TypeError):
        StudyVersion.objects.filter(organization=client.organization).update(number=9)


def test_invalid_questions_are_rejected(make_member) -> None:  # type: ignore[no-untyped-def]
    client = make_member()
    base = f"/api/v1/orgs/{client.organization.id}/studies"
    bad = {
        "title": "x",
        "draft_questions": [{"text": "Pick", "kind": "choice", "options": ["one"]}],
    }
    assert client.post(base, bad, format="json", headers=KEY).status_code == 400


def test_publishing_needs_questions(make_member) -> None:  # type: ignore[no-untyped-def]
    client = make_member()
    base = f"/api/v1/orgs/{client.organization.id}/studies"
    study = client.post(base, {"title": "Empty"}, format="json", headers=KEY).json()
    response = client.post(
        f"{base}/{study['id']}/publish", headers={"Idempotency-Key": "publish-002"}
    )
    assert response.status_code == 400
