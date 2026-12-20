import csv
import io

import pytest

from apps.analysis.models import AnalysisRun, Evidence
from apps.common import outbox
from apps.common.models import AuditEvent, OutboxMessage
from tests.test_interviews import Participant

pytestmark = pytest.mark.django_db
STORIES = [
    "I take the bus because parking downtown is too expensive",
    "The bus is slow but parking costs a fortune",
    "Cycling mostly, parking was a nightmare",
    "I drive, though parking is hard to find",
    "Train then walk, I gave up on parking",
    "Bus, parking is impossible near the office",
]


def complete(token: str, story: str) -> None:
    person = Participant(token)
    person.start()
    for line in ("yes", story, "3", "Never", "no"):
        person.say(line)


def run_pending() -> None:
    for message in OutboxMessage.objects.filter(status="pending"):
        outbox.run(str(message.id))


def test_every_finding_links_to_a_real_quote(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    for story in STORIES:
        complete(invite()[1], story)
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/findings"
    assert client.post(url).status_code == 202
    run_pending()
    findings = client.get(url).json()
    assert findings["interview_count"] == 6
    assert findings["themes"], findings
    for theme in findings["themes"]:
        assert theme["interview_count"] >= 5
        for evidence in theme["evidence"]:
            assert evidence["quote"] in STORIES
    for evidence in Evidence.objects.filter(organization=client.organization):
        assert evidence.quote in evidence.turn.text
    assert findings["scales"] == {"q_scale": {"3": 6}}
    assert [q["id"] for q in findings["questions"]] == ["q_open", "q_scale", "q_choice"]


def test_analysing_the_same_answers_twice_creates_no_duplicates(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    for story in STORIES:
        complete(invite()[1], story)
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/findings"
    client.post(url)
    run_pending()
    themes_before = client.get(url).json()["themes"]
    client.post(url)
    run_pending()
    assert AnalysisRun.objects.filter(organization=client.organization).count() == 1
    assert client.get(url).json()["themes"] == themes_before


def test_small_groups_are_hidden(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    for story in STORIES[:2]:
        complete(invite()[1], story)
    url = f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/findings"
    client.post(url)
    run_pending()
    findings = client.get(url).json()
    assert findings["themes"] == []
    assert findings["hidden_small_groups"] > 0
    assert findings["scales"] == {}
    assert findings["choices"] == {}


def test_export_is_audited_and_safe_for_spreadsheets(live_study) -> None:  # type: ignore[no-untyped-def]
    client, study, invite = live_study
    complete(invite()[1], '=HYPERLINK("http://evil") is how I commute, honestly')
    response = client.get(f"/api/v1/orgs/{client.organization.id}/studies/{study.id}/export.csv")
    rows = list(csv.reader(io.StringIO(b"".join(response.streaming_content).decode())))
    assert rows[0][2] == "How do you get to work?"
    assert rows[1][2].startswith("'=")
    assert AuditEvent.objects.filter(action="answers.exported").count() == 1
