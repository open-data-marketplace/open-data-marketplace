"""All registered MCP families share safe typed failures without changing success contracts."""

import json
import re
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.core.logging import configure_logging
from app.data_products.declaration_errors import (
    DeclarationIssue,
    declaration_error,
)
from app.data_products.odps_validation import parse_declaration
from app.mcp import runtime, service
from app.mcp.audit import committed_outcome
from app.mcp.navigation import NavigationError
from tests.mcp.test_mcp_contract_audit import REGISTERED_TOOLS, VALID_INPUTS, call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client


@pytest.fixture(autouse=True)
def application_logging() -> None:
    # MCP diagnostics are observed after normal server logging startup, including standalone test runs.
    configure_logging()


def error_payload(result: dict) -> NavigationError:
    # A failed call remains an MCP error, never a successful empty business response.
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    assert set(payload) == {"code", "message", "retryable", "correlation_id"}
    return NavigationError.model_validate(payload)


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_every_tool_has_typed_safe_service_errors(mcp_client, monkeypatch, name):
    # Old discovery, maturity, navigation and mutations all reach the same sanitized boundary.
    authenticated = MagicMock(side_effect=HTTPException(422, "SECRET-INPUT-DETAIL"))
    monkeypatch.setattr(
        service,
        "authenticate_independent_read"
        if name == "data_management_search"
        else "run_authenticated",
        authenticated,
    )
    problem = error_payload(call(mcp_client, name, VALID_INPUTS[name]))
    assert problem.code == "invalid_input" and not problem.retryable
    assert problem.correlation_id is None
    assert "SECRET" not in problem.model_dump_json()
    assert authenticated.call_args.kwargs["tool_name"] == name


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_every_tool_has_typed_validation_without_execution(
    mcp_client, monkeypatch, name
):
    # Rejected author/credential-like arguments must not reach authentication or business work.
    authenticated = MagicMock()
    monkeypatch.setattr(
        service,
        "authenticate_independent_read"
        if name == "data_management_search"
        else "run_authenticated",
        authenticated,
    )
    problem = error_payload(
        call(mcp_client, name, VALID_INPUTS[name] | {"actor_override": "SECRET-AUTHOR"})
    )
    assert problem.code == "invalid_input" and not problem.retryable
    assert "SECRET" not in problem.model_dump_json()
    authenticated.assert_not_called()


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_every_tool_has_typed_authentication_denial(mcp_client, monkeypatch, name):
    # Anonymous calls fail before opening any database session, including confirmed writes.
    factory = MagicMock()
    monkeypatch.setattr(service, "SessionLocal", factory)
    problem = error_payload(call(mcp_client, name, VALID_INPUTS[name]))
    assert problem.code == "authentication_required" and not problem.retryable
    assert "Authentication is required" in problem.message
    factory.assert_not_called()


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_missing_and_forbidden_entity_failures_remain_concealed(name):
    # Ordinary resource denials are identical; capability-only maturity guidance contains no identity.
    forbidden = NavigationError.model_validate_json(
        runtime._safe_error(HTTPException(403, "SECRET-PROTECTED-ID"), name)
    )
    missing = NavigationError.model_validate_json(
        runtime._safe_error(HTTPException(404, "SECRET-MISSING-ID"), name)
    )
    assert forbidden.code == missing.code == "not_found_or_forbidden"
    assert not forbidden.retryable and not missing.retryable
    assert "SECRET" not in forbidden.model_dump_json() + missing.model_dump_json()
    if "requires explicit read capability" not in forbidden.message:
        assert forbidden == missing


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "invalid_input"),
        (409, "changed"),
        (410, "expired"),
        (408, "timeout"),
        (504, "timeout"),
        (503, "unavailable"),
    ],
)
def test_retry_guidance_respects_outcome_and_mutation(name, status, code):
    # Transient read guidance never invites an automatic retry of an uncertain mutation.
    problem = NavigationError.model_validate_json(
        runtime._safe_error(HTTPException(status, "SECRET-DIAGNOSTICS"), name)
    )
    assert problem.code == code
    annotations = REGISTERED_TOOLS[name].annotations
    assert annotations is not None
    assert problem.retryable == (
        annotations.read_only_hint is True and status in {408, 503, 504}
    )
    assert "SECRET" not in problem.model_dump_json()


@pytest.mark.parametrize("tool", ["business_term_update", "business_term_publish"])
def test_term_precondition_failures_require_workspace_review(tool):
    # Stale edits/publications are conflicts, never an instruction to retry unavailable infrastructure.
    problem = json.loads(
        runtime._safe_error(HTTPException(412, "SECRET-DIAGNOSTICS"), tool)
    )
    assert problem["code"] == "changed" and problem["retryable"] is False
    assert "workspace" in problem["message"] and "SECRET" not in json.dumps(problem)


def test_term_publication_conflict_requires_human_proposal_resolution():
    # A rejected publication never invites automatic retries of separately governed proposals.
    problem = json.loads(
        runtime._safe_error(HTTPException(409, "SECRET"), "business_term_publish")
    )
    assert problem["code"] == "changed" and problem["retryable"] is False
    assert "human workflow" in problem["message"] and "SECRET" not in json.dumps(
        problem
    )


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
@pytest.mark.parametrize("failure", [RuntimeError, TimeoutError])
def test_unexpected_failures_have_correlated_safe_errors(
    mcp_client, monkeypatch, caplog, name, failure
):
    # Server errors expose only a support reference; failed writes execute once and are not auto-retryable.
    authenticated = MagicMock(side_effect=failure("SECRET-PROVIDER-OR-DATABASE"))
    monkeypatch.setattr(
        service,
        "authenticate_independent_read"
        if name == "data_management_search"
        else "run_authenticated",
        authenticated,
    )
    problem = error_payload(call(mcp_client, name, VALID_INPUTS[name]))
    assert problem.code == ("timeout" if failure is TimeoutError else "unavailable")
    annotations = REGISTERED_TOOLS[name].annotations
    assert annotations is not None
    assert problem.retryable == (annotations.read_only_hint is True)
    assert problem.correlation_id is not None
    assert re.fullmatch(r"[0-9a-f]{32}", problem.correlation_id)
    assert problem.correlation_id in caplog.text
    assert "SECRET" not in problem.model_dump_json() + caplog.text
    authenticated.assert_called_once()


def test_access_review_conflict_keeps_readable_recovery_guidance():
    # Structured conflict codes do not remove the established human review instructions.
    problem = NavigationError.model_validate_json(
        runtime._safe_error(HTTPException(409), "data_product_execute_access_request")
    )
    assert problem.code == "changed" and not problem.retryable
    assert problem.message == (
        "Access request conflicts with the saved review. Reload it or prepare a new request."
    )


def test_publication_standard_version_guidance_survives_http_transport(
    mcp_client, monkeypatch
):
    # Keep the domain's actionable standard error without exposing the rejected submitted value.
    with pytest.raises(HTTPException) as rejected:
        parse_declaration({"apiVersion": "SECRET-UNSUPPORTED-VERSION"})
    monkeypatch.setattr(
        service, "run_authenticated", MagicMock(side_effect=rejected.value)
    )
    result = call(
        mcp_client,
        "data_product_validate_publication",
        {"declaration": {"apiVersion": "SECRET-UNSUPPORTED-VERSION"}},
    )
    assert result["isError"]
    problem = json.loads(result["content"][0]["text"])
    assert problem["code"] == "invalid_input"
    assert problem["diagnostics"][0]["code"] == "STANDARD_VERSION"
    assert problem["diagnostics"][0]["path"] == "/apiVersion"
    assert "v1.1.0" in problem["diagnostics"][0]["message"]
    assert "SECRET" not in json.dumps(problem)


@pytest.mark.parametrize(
    "tool",
    [
        "data_product_validate_publication",
        "data_product_publish",
        "data_product_create_publication_draft",
    ],
)
@pytest.mark.parametrize(
    "code,path,status",
    [
        ("DECLARATION_PARSE", "/kind", 422),
        ("PUBLICATION_PROFILE", "/customProperties/0/value/profile", 422),
        ("PUBLICATION_REVISION_CONFLICT", "/expected_revision", 409),
        ("DOMAIN_CONTRIBUTION_DISABLED", "/domain", 403),
        ("DOMAIN_SCOPE_UNAVAILABLE", "/domain", 403),
    ],
)
def test_publication_http_diagnostics_keep_recovery_and_stable_codes(
    mcp_client, monkeypatch, tool, code, path, status
):
    # Only reviewed publication diagnostics acquire structured guidance; top-level compatibility stays intact.
    rejected = declaration_error("SECRET-SQL-AND-IDENTITY", code, path, status=status)
    monkeypatch.setattr(service, "run_authenticated", MagicMock(side_effect=rejected))
    arguments: dict[str, object] = {"declaration": {"apiVersion": "v1.1.0"}}
    if tool != "data_product_validate_publication":
        arguments["confirmed"] = True
    result = call(mcp_client, tool, arguments)
    assert result["isError"]
    problem = json.loads(result["content"][0]["text"])
    assert (
        problem["code"]
        == {
            403: "not_found_or_forbidden",
            409: "changed",
            422: "invalid_input",
        }[status]
    )
    assert problem["retryable"] is False
    assert problem["correlation_id"] is None
    diagnostic = problem["diagnostics"][0]
    assert diagnostic["code"] == code and diagnostic["path"] == path
    assert "data_product_validate_publication" in problem["message"]
    if status == 409:
        assert "validate again" in diagnostic["message"]
        assert "new expected_revision" in diagnostic["message"]
    assert "SECRET" not in json.dumps(problem)


def test_hostile_publication_fields_and_raw_errors_do_not_cross_http(
    mcp_client, monkeypatch, caplog
):
    # Schema issue paths can contain submitted keys; neither those keys nor raw error attributes may escape.
    rejected = declaration_error(
        "SECRET-PROVIDER",
        "PUBLICATION_PROFILE",
        issues=[
            DeclarationIssue(
                code="PUBLICATION_PROFILE",
                path="/customProperties/0/value/SECRET-PASSWORD",
                message="SECRET-SQL",
            )
        ],
    )
    assert isinstance(rejected.detail, dict)
    rejected.detail["input"] = "SECRET-CREDENTIAL"
    monkeypatch.setattr(service, "run_authenticated", MagicMock(side_effect=rejected))
    result = call(
        mcp_client,
        "data_product_validate_publication",
        {"declaration": {"SECRET-IDENTITY": "SECRET-CREDENTIAL"}},
    )
    problem = json.loads(result["content"][0]["text"])
    assert result["isError"]
    assert problem["diagnostics"][0]["path"] == "/"
    assert "SECRET" not in json.dumps(result)
    assert "SECRET" not in caplog.text


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_publication_diagnostics_cannot_override_concealment_or_server_errors(status):
    # Even a recognised code cannot turn an authorization or internal failure into field-level disclosure.
    error = declaration_error(
        "SECRET-IDENTITY", "STANDARD_VERSION", "/apiVersion", status=status
    )
    problem = json.loads(runtime._safe_error(error, "data_product_publish"))
    assert "diagnostics" not in problem
    assert (
        problem["code"]
        == {
            401: "authentication_required",
            403: "not_found_or_forbidden",
            404: "not_found_or_forbidden",
            500: "unavailable",
        }[status]
    )
    assert "SECRET" not in json.dumps(problem)


@pytest.mark.parametrize("tool", ["data_product_publish", "data_product_get"])
def test_unreviewed_diagnostics_keep_the_existing_generic_error(tool):
    # Unreviewed business codes and non-publication callers do not gain a route to arbitrary exception details.
    code = "OWNER_REFERENCE" if tool == "data_product_publish" else "STANDARD_VERSION"
    error = declaration_error("SECRET-OWNER", code, "/SECRET-OWNER")
    problem = json.loads(runtime._safe_error(error, tool))
    assert set(problem) == {"code", "message", "retryable", "correlation_id"}
    assert problem["code"] == "invalid_input"
    assert "SECRET" not in json.dumps(problem)


def test_committed_publication_keeps_recovery_without_reexecution_guidance():
    # Losing a committed release response still requires reconciliation, never publishing a second intent.
    error = committed_outcome("committed-reference")
    problem = json.loads(runtime._safe_error(error, "data_product_publish"))
    assert problem["code"] == "mutation_committed"
    assert problem["correlation_id"] == "committed-reference"
    assert problem["retryable"] is False
    assert "original request ID" in problem["message"]
    assert "diagnostics" not in problem


def test_contribution_denials_are_explained_without_echoing_internal_details():
    # Both assistant channels explain authorized contribution restrictions while continuing to conceal ordinary resource denials.
    from app.agent.execution import failure

    error = HTTPException(
        403,
        {
            "code": "DOMAIN_CONTRIBUTION_DISABLED",
            "message": "SECRET internal context",
            "domain_id": 999,
        },
    )
    mcp = NavigationError.model_validate_json(
        runtime._safe_error(error, "data_issue_create")
    )
    native = failure(error)
    assert mcp.code == native.code == "domain_contribution_disabled"
    assert mcp.message == native.message
    assert not mcp.retryable and not native.retryable
    assert "SECRET" not in mcp.model_dump_json() + native.model_dump_json()
    assert "999" not in mcp.model_dump_json() + native.model_dump_json()
