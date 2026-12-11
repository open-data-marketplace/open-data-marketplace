"""Remediation drafts disclose classifications, owner IDs/roles and today, never narratives."""

import json
from datetime import date, datetime
from unittest.mock import MagicMock

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError
from pydantic import SecretStr

from app.agent.providers import IncompleteGenerationError
from app.agent.settings import AgentSettings
from app.authorization.contributions import ContributionDecision
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_issues import remediation_suggestions
from app.data_issues.model import DataIssue, DataIssueSubject
from app.data_issues.schemas import AssignmentCandidate, RemediationSuggestions
from app.main import app
from app.users.model import User

PATH = "/data-issues/15/suggest-actions"
REQUEST = {"expected_version": 4}
ACTIONS = [
    {
        "title": "Review the validation rule",
        "assigned_to_id": 8,
        "estimated_working_days": 1,
    },
    {
        "title": "Correct the transformation",
        "assigned_to_id": 12,
        "estimated_working_days": 3,
    },
    {
        "title": "Validate the result",
        "assigned_to_id": None,
        "estimated_working_days": 5,
    },
]
ROSTER = [
    AssignmentCandidate(
        id=8, name="Private planner", role="steward", domain_kind="data_domain"
    ),
    AssignmentCandidate(
        id=12, name="Private owner", role="data_domain_owner", domain_kind="data_domain"
    ),
]


@pytest.fixture(autouse=True)
def enabled_contributions(monkeypatch):
    # Real PostgreSQL tests cover the service write fence; this fake store isolates remediation generation.
    monkeypatch.setattr(
        "app.data_issues.service.require_resource_contribution",
        lambda *args, **kwargs: None,
    )
    # Fake-session tests isolate existing authority; PostgreSQL policy tests exercise configured restrictions.
    monkeypatch.setattr(
        "app.data_issues.service.availability",
        lambda *args: ContributionDecision(allowed=True),
    )


@pytest.fixture
def generation(monkeypatch):
    # Exercise real authorization and HTTP validation while replacing storage and outbound transport.
    issue = DataIssue(
        id=15,
        row_version=4,
        status="TRIAGE",
        category="QUALITY",
        quality_dimension="VALIDITY",
        non_quality_issue_type="ACCESS",
        title="Private customer name",
        description="Private account records and credentials",
        observed_outcome="Private record values",
        root_cause="Private transformation SQL",
        planning_notes="Private evidence URL",
        data_domain_id=9,
        owner_id=8,
        reporter_id=8,
        subjects=[DataIssueSubject(asset_id=999, role="PRIMARY")],
    )
    db = MagicMock()
    db.scalar.return_value = issue
    actor = User(id=8, role="admin", is_disabled=False)
    provider = MagicMock()
    provider.generate_structured_with_timeout.return_value = (
        RemediationSuggestions.model_validate({"actions": ACTIONS})
    )
    monkeypatch.setattr(
        remediation_suggestions, "generation_provider", lambda _: provider
    )
    monkeypatch.setattr(
        remediation_suggestions,
        "agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-key")),
    )
    monkeypatch.setattr(
        remediation_suggestions.service, "assignment_candidates", lambda *args: ROSTER
    )
    monkeypatch.setattr(
        remediation_suggestions.service, "now_utc", lambda: datetime(2026, 11, 13, 12)
    )
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    yield issue, actor, db, provider
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def test_allowlisted_payload_and_locally_resolved_owners_and_dates(generation):
    # Names and narratives stay local while eligible IDs/roles and today's date guide the proposals.
    _, _, db, provider = generation
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 200
    assert response.json() == {
        "actions": [
            {
                **ACTIONS[0],
                "assigned_to_name": "Private planner",
                "target_date": "2026-11-16",
            },
            {
                **ACTIONS[1],
                "assigned_to_name": "Private owner",
                "target_date": "2026-11-18",
            },
            {**ACTIONS[2], "assigned_to_name": None, "target_date": "2026-11-20"},
        ]
    }
    assert response.headers["Cache-Control"] == "no-store"
    arguments = provider.generate_structured_with_timeout.call_args.kwargs
    assert json.loads(arguments["input"]) == {
        "category": "QUALITY",
        "quality_dimension": "VALIDITY",
        "non_quality_issue_type": None,
        "subject_type": "asset",
        "today": "2026-11-13",
        "assignee_options": [
            {"id": 8, "role": "steward"},
            {"id": 12, "role": "data_domain_owner"},
        ],
    }
    assert arguments["text_format"] is RemediationSuggestions
    assert "Private" not in json.dumps(arguments, default=str)
    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.flush.assert_not_called()


def test_non_quality_context_excludes_hidden_dimension(generation):
    # A stale quality selection must not steer a non-quality remediation plan.
    issue, _, _, provider = generation
    issue.category = "ACCESS"
    issue.subjects = []
    assert TestClient(app).post(PATH, json=REQUEST).status_code == 200
    assert json.loads(
        provider.generate_structured_with_timeout.call_args.kwargs["input"]
    ) == {
        "category": "ACCESS",
        "quality_dimension": None,
        "non_quality_issue_type": "ACCESS",
        "subject_type": None,
        "today": "2026-11-13",
        "assignee_options": [
            {"id": 8, "role": "steward"},
            {"id": 12, "role": "data_domain_owner"},
        ],
    }


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ("disabled", 403),
        ("unauthorized", 403),
        ("missing", 404),
        ("stale", 409),
        ("stage", 409),
        ("unclassified", 422),
        ("unsafe_category", 422),
        ("unsafe_dimension", 422),
        ("unconfigured", 503),
    ],
)
def test_invalid_or_unauthorized_issue_cannot_reach_provider(
    generation, monkeypatch, change, status
):
    issue, actor, db, provider = generation
    if change == "disabled":
        actor.is_disabled = True
    elif change == "unauthorized":
        actor.role = "guest"
        issue.owner_id = 20
    elif change == "missing":
        db.scalar.return_value = None
    elif change == "stale":
        issue.row_version = 5
    elif change == "stage":
        issue.status = "IN_PROGRESS"
    elif change == "unclassified":
        issue.category = None
    elif change == "unsafe_category":
        issue.category = "Private data in a forged category"
    elif change == "unsafe_dimension":
        issue.quality_dimension = "Private data in a forged dimension"
    else:
        monkeypatch.setattr(
            remediation_suggestions, "agent_settings", lambda: AgentSettings()
        )
    assert TestClient(app).post(PATH, json=REQUEST).status_code == status
    provider.generate_structured_with_timeout.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"expected_version": 4, "context": "Private notes"},
        {"expected_version": 4, "domain_name": "Private domain"},
        {"expected_version": 0},
    ],
)
def test_request_rejects_free_text_and_invalid_version(generation, payload):
    assert TestClient(app).post(PATH, json=payload).status_code == 422
    generation[3].generate_structured_with_timeout.assert_not_called()


@pytest.mark.parametrize(
    "actions",
    [
        [],
        [ACTIONS[0]],
        [{**ACTIONS[0], "title": str(i)} for i in range(5)],
        [{**ACTIONS[0], "title": ""}, ACTIONS[1]],
        [{**ACTIONS[0], "title": "Review"}, {**ACTIONS[1], "title": " review "}],
        [{**ACTIONS[0], "title": "A" * 256}, ACTIONS[1]],
        [{**ACTIONS[0], "estimated_working_days": 0}, ACTIONS[1]],
        [{**ACTIONS[0], "estimated_working_days": -1}, ACTIONS[1]],
        [{**ACTIONS[0], "estimated_working_days": 366}, ACTIONS[1]],
        [{**ACTIONS[0], "estimated_working_days": 1.5}, ACTIONS[1]],
    ],
)
def test_invalid_output_cannot_be_presented_as_success(generation, actions):
    # Revalidate final provider output instead of trusting malformed adapter results.
    result = MagicMock()
    result.model_dump.return_value = {"actions": actions}
    generation[3].generate_structured_with_timeout.return_value = result
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 502
    assert "valid, distinct actions" in response.json()["detail"]
    generation[2].commit.assert_not_called()


@pytest.mark.parametrize("count", [2, 4])
def test_valid_output_count_boundaries(generation, count):
    generation[
        3
    ].generate_structured_with_timeout.return_value = (
        RemediationSuggestions.model_validate(
            {
                "actions": [
                    {**ACTIONS[0], "title": f"Action {index}"} for index in range(count)
                ]
            }
        )
    )
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 200
    assert len(response.json()["actions"]) == count


def test_generated_owner_must_be_in_offered_roster(generation):
    # An invented user ID cannot become an owner proposal.
    generation[
        3
    ].generate_structured_with_timeout.return_value = (
        RemediationSuggestions.model_validate(
            {"actions": [{**ACTIONS[0], "assigned_to_id": 999}, ACTIONS[1]]}
        )
    )
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 502
    assert (
        response.json()["detail"]
        == "AI returned an ineligible action owner. Please try again."
    )
    generation[2].commit.assert_not_called()


def test_no_candidates_permits_unassigned_proposals(generation, monkeypatch):
    monkeypatch.setattr(
        remediation_suggestions.service, "assignment_candidates", lambda *args: []
    )
    generation[
        3
    ].generate_structured_with_timeout.return_value = (
        RemediationSuggestions.model_validate(
            {"actions": [{**action, "assigned_to_id": None} for action in ACTIONS]}
        )
    )
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 200
    assert all(
        action["assigned_to_id"] is None for action in response.json()["actions"]
    )
    assert (
        json.loads(
            generation[3].generate_structured_with_timeout.call_args.kwargs["input"]
        )["assignee_options"]
        == []
    )


def test_uncontrolled_roster_role_cannot_be_submitted(generation, monkeypatch):
    monkeypatch.setattr(
        remediation_suggestions.service,
        "assignment_candidates",
        lambda *args: [
            AssignmentCandidate(
                id=8,
                name="Private",
                role="Private injected role",
                domain_kind="data_domain",
            )
        ],
    )
    assert TestClient(app).post(PATH, json=REQUEST).status_code == 422
    generation[3].generate_structured_with_timeout.assert_not_called()


@pytest.mark.parametrize(
    ("today", "days", "target"),
    [
        (date(2026, 11, 13), 1, date(2026, 11, 16)),
        (date(2026, 11, 14), 1, date(2026, 11, 16)),
        (date(2026, 11, 15), 5, date(2026, 11, 20)),
        (date(2026, 11, 16), 5, date(2026, 11, 23)),
        (date(2026, 12, 31), 1, date(2027, 1, 1)),
        (date(2028, 2, 28), 1, date(2028, 2, 29)),
    ],
)
def test_targets_skip_weekends_without_assuming_holidays(today, days, target):
    assert remediation_suggestions.working_day_target(today, days) == target


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("timeout", 504),
        ("busy", 503),
        ("connection", 502),
        ("rejected", 502),
        ("incomplete", 502),
    ],
)
def test_provider_failures_are_explicit_and_sanitized(generation, kind, status):
    request = httpx.Request("POST", "https://ai.example.test")
    failures = {
        "timeout": APITimeoutError(request=request),
        "busy": RateLimitError(
            "Private details", response=httpx.Response(429, request=request), body=None
        ),
        "connection": APIConnectionError(message="Private details", request=request),
        "rejected": APIStatusError(
            "Private details", response=httpx.Response(403, request=request), body=None
        ),
        "incomplete": IncompleteGenerationError("Private details"),
    }
    generation[3].generate_structured_with_timeout.side_effect = failures[kind]
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == status
    assert "Private details" not in response.text
    generation[2].commit.assert_not_called()
