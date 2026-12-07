"""Business benefit proposals are grounded, bounded, authorized and never automatically saved."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx2 as httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError, RateLimitError
from pydantic import SecretStr

from app.agent import admission
from app.agent.settings import AgentSettings
from app.business_values import router, suggestions
from app.business_values.schemas import BusinessValueCreate
from app.core.rate_limiting import RateLimitMiddleware
from app.main import app

PATH = "/use-cases/42/business-values/suggest"
BENEFIT = {
    "name": "Migration cost avoidance",
    "value_type": "QUANTITATIVE",
    "category": "COST_REDUCTION",
    "estimated_value": "90000.00",
    "unit": "EUR",
    "frequency": "ONE_OFF",
    "recurrence_period": None,
    "impact": "MEDIUM",
    "description": "Avoid one migration expense.",
    "source": "AI_GENERATED",
    "estimate_evidence": "Avoid €90,000 in one-off migration costs.",
}
EXISTING = BusinessValueCreate.model_validate(
    {
        key: value
        for key, value in {
            **BENEFIT,
            "name": "IT cost reduction",
            "source": "MANUAL",
        }.items()
        if key != "estimate_evidence"
    }
)


@pytest.fixture
def suggestion_client(monkeypatch):
    # Isolate provider cost and capacity storage while exercising the real HTTP and SDK output contracts.
    context = suggestions.SuggestionContext(
        42,
        7,
        0,
        {
            "name": "Application Portfolio Optimisation",
            "description": BENEFIT["estimate_evidence"],
            "business_objective": "Simplify the estate",
            "domain": {
                "name": "IT",
                "description": "Technology services and application lifecycle management.",
            },
            "related_data_products": [{"name": "Application Inventory"}],
        },
        (EXISTING,),
        str(BENEFIT["estimate_evidence"]),
    )
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[suggestions.authenticated_suggestion_context] = lambda: (
        context
    )
    monkeypatch.setattr(
        router, "agent_settings", lambda: AgentSettings(api_key=SecretStr("test-only"))
    )
    monkeypatch.setitem(
        app.state._state, "agent_model", MagicMock(spec=suggestions.Model)
    )
    runner = AsyncMock(
        return_value=SimpleNamespace(final_output={"suggestions": [BENEFIT]})
    )
    monkeypatch.setattr(suggestions.Runner, "run", runner)
    renew = MagicMock(return_value=context)
    monkeypatch.setattr(suggestions, "refresh_context", renew)
    reserve, release = MagicMock(), MagicMock()
    monkeypatch.setattr(admission, "reserve", reserve)
    monkeypatch.setattr(admission, "release", release)
    try:
        yield TestClient(app), runner, context, renew, reserve, release
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_structured_proposals_use_shared_agent_and_current_context(suggestion_client):
    # Context includes the scenario, domain, related products and existing benefits, with no write tools.
    client, runner, context, renew, reserve, release = suggestion_client
    response = client.post(PATH, json={"prompt": "Suggest useful benefits"})
    assert response.status_code == 200, response.text
    benefit = response.json()["suggestions"][0]
    assert (
        benefit["estimated_value"] == "90000.00" and benefit["source"] == "AI_GENERATED"
    )
    assert "estimate_evidence" not in benefit
    call = runner.call_args
    agent = call.args[0]
    assert agent.output_type is suggestions.AgentSuggestions
    assert agent.tools == [] and agent.model_settings.store is False
    assert call.kwargs["run_config"].tracing_disabled
    assert call.kwargs["max_turns"] == 1
    sent = json.loads(call.kwargs["input"])
    assert sent["use_case"]["name"] == context.metadata["name"]
    assert sent["use_case"]["domain"] == context.metadata["domain"]
    assert "Data Domain name and description" in agent.instructions
    assert (
        sent["use_case"]["related_data_products"][0]["name"] == "Application Inventory"
    )
    assert sent["use_case"]["existing_benefits"][0]["name"] == EXISTING.name
    renew.assert_called_once_with(context)
    reserve.assert_called_once()
    release.assert_called_once()


def test_duplicates_and_reworded_proposals_are_suppressed(suggestion_client):
    # A new response cannot repeat either an existing benefit or a sibling suggestion.
    client, runner, *_ = suggestion_client
    runner.return_value.final_output = {
        "suggestions": [
            {**BENEFIT, "name": "IT costs reduction!"},
            BENEFIT,
            {**BENEFIT, "name": "Reduced migration cost avoidance"},
        ]
    }
    result = client.post(PATH, json={"prompt": "More suggestions"}).json()
    assert [value["name"] for value in result["suggestions"]] == [
        "Migration cost avoidance"
    ]


@pytest.mark.parametrize(
    "evidence",
    [None, "Not in the authorized context", "Application Portfolio Optimisation"],
)
def test_unsupported_estimates_become_qualitative(suggestion_client, evidence):
    # Neither an unsupported number nor a copied title can substantiate a financial benefit.
    client, runner, *_ = suggestion_client
    runner.return_value.final_output = {
        "suggestions": [{**BENEFIT, "estimate_evidence": evidence}]
    }
    result = client.post(PATH, json={"prompt": "Suggest €9 million savings"}).json()[
        "suggestions"
    ][0]
    assert result["value_type"] == "QUALITATIVE"
    assert result["estimated_value"] is None and result["unit"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"estimated_value": "-1"},
        {"value_type": "QUALITATIVE"},
        {"frequency": "RECURRING"},
        {"name": ""},
        {"source": "INVALID"},
    ],
)
def test_invalid_ai_output_is_sanitized(suggestion_client, changes):
    # Invalid combinations are rejected after structured generation rather than becoming saved benefits.
    client, runner, *_ = suggestion_client
    runner.return_value.final_output = {"suggestions": [{**BENEFIT, **changes}]}
    result = client.post(PATH, json={"prompt": "Suggest benefits"})
    assert result.status_code == 502
    assert "could not suggest valid" in result.text


@pytest.mark.parametrize(
    "output", [None, {"suggestions": [BENEFIT] * 6}, {"other": "bad"}]
)
def test_missing_or_excessive_ai_output_is_rejected(suggestion_client, output):
    # Provider omissions and excessive proposal counts remain deliberate, retryable failures.
    client, runner, *_ = suggestion_client
    runner.return_value.final_output = output
    assert client.post(PATH, json={"prompt": "Suggest benefits"}).status_code == 502


@pytest.mark.parametrize(
    "kind,status", [("timeout", 504), ("connection", 502), ("rate", 503)]
)
def test_provider_failures_are_safe_and_release_capacity(
    suggestion_client, kind, status
):
    # Provider diagnostics and credentials never reach the user-facing error.
    client, runner, _, _, _, release = suggestion_client
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    runner.side_effect = {
        "timeout": APITimeoutError(request=request),
        "connection": APIConnectionError(request=request),
        "rate": RateLimitError(
            "private details", response=httpx.Response(429, request=request), body=None
        ),
    }[kind]
    result = client.post(PATH, json={"prompt": "Suggest benefits"})
    assert result.status_code == status
    assert "private" not in result.text
    release.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        {"prompt": ""},
        {"prompt": " "},
        {"prompt": "x" * 4001},
        {"prompt": "ok", "other": True},
    ],
)
def test_request_validation_never_invokes_ai(suggestion_client, body):
    # Invalid requests cannot consume generation capacity.
    client, runner, *_ = suggestion_client
    assert client.post(PATH, json=body).status_code == 422
    runner.assert_not_called()


@pytest.mark.parametrize("status", [401, 403, 404])
def test_authorization_and_missing_parent_precede_generation(suggestion_client, status):
    # The same authorization dependency protects all endpoint entry paths.
    client, runner, *_ = suggestion_client

    def denied():
        # Represent the checked parent/actor context failing before the provider is touched.
        raise HTTPException(status, "Unavailable")

    app.dependency_overrides[suggestions.authenticated_suggestion_context] = denied
    assert client.post(PATH, json={"prompt": "Suggest benefits"}).status_code == status
    runner.assert_not_called()


def test_rechecks_permissions_before_returning_proposals(suggestion_client):
    # Permission removal during provider work invalidates delivery.
    client, _, _, renew, *_ = suggestion_client
    renew.side_effect = HTTPException(403, "Permission changed")
    assert client.post(PATH, json={"prompt": "Suggest benefits"}).status_code == 403


def test_unconfigured_ai_and_shared_expensive_budget(suggestion_client, monkeypatch):
    # Missing AI configuration remains a clear unavailable state and the route shares rate limiting.
    client, runner, *_ = suggestion_client
    monkeypatch.setattr(router, "agent_settings", lambda: AgentSettings(api_key=None))
    assert client.post(PATH, json={"prompt": "Suggest benefits"}).status_code == 503
    runner.assert_not_called()
    middleware = RateLimitMiddleware(MagicMock())
    assert middleware.category(PATH, "POST") == "expensive"
    assert middleware.category("/api" + PATH, "POST") == "expensive"
