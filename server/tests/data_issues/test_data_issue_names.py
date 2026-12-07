"""Keep Data Issue participant labels readable without changing account identities."""

from unittest.mock import MagicMock

import pytest

from app.data_issues import service
from app.data_issues.model import DataIssue, DataIssueEvent, DataIssueRevision
from app.data_issues.service import _person_name
from app.users.model import User


@pytest.mark.parametrize(
    ("firstname", "lastname", "display_name", "expected"),
    [
        ("Beatriz", "Rocha", None, "Beatriz Rocha"),
        (" Beatriz ", " Rocha ", "B. Rocha", "Beatriz Rocha"),
        ("Beatriz", "", None, "Beatriz"),
        ("", "Rocha", None, "Rocha"),
        ("", "", "B. Rocha", "B. Rocha"),
        (" ", "", None, "beatriz.rocha"),
    ],
)
def test_participants_prefer_firstname_lastname(
    firstname: str, lastname: str, display_name: str | None, expected: str
) -> None:
    # Full names take precedence over aliases; incomplete profiles retain a usable label.
    person = User(
        username="beatriz.rocha",
        firstname=firstname,
        lastname=lastname,
        display_name=display_name,
    )
    assert _person_name(person) == expected


@pytest.mark.parametrize("system_actor", [False, True])
def test_timeline_and_revision_share_participant_names(
    monkeypatch: pytest.MonkeyPatch, system_actor: bool
) -> None:
    # Version history retains the same full-name snapshot as its originating timeline event.
    person = User(
        id=7,
        username="beatriz.rocha",
        firstname="Beatriz",
        lastname="Rocha",
        display_name="B. Rocha",
    )
    issue = DataIssue(id=3, reference="DI-3", status="NEW")
    db = MagicMock()
    monkeypatch.setattr(service, "issue_snapshot", lambda db, issue, *, current: {})

    service.event_for(db, issue, None if system_actor else person, "created")

    event, revision = (call.args[0] for call in db.add.call_args_list)
    assert isinstance(event, DataIssueEvent)
    assert isinstance(revision, DataIssueRevision)
    expected_name = None if system_actor else "Beatriz Rocha"
    expected_kind = "system" if system_actor else "user"
    assert event.actor_name == revision.actor_name == expected_name
    assert event.actor_kind == revision.actor_kind == expected_kind
    assert revision.revision_number == 1
