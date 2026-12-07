"""Deterministic contract, intent and authority checks for governed issue creation."""

import asyncio
import json
from typing import get_args
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.authorization.principal import AgentPrincipal
from app.data_issues import service
from app.data_issues.schemas import Category, Severity, SubjectType
from app.external_agents.permissions import granted_tool_names, require_tool
from app.external_agents.router import list_tools
from app.mcp.tools import mcp
from app.mcp.tools.data_issue_create import DataIssueCreateInput
from app.users.model import User
from tests.mcp.test_mcp_contract_audit import call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

PAYLOAD = {
    "title": "Missing customer identifiers",
    "description": "The approved reconciliation found missing values.",
    "data_domain_id": 12,
    "subjects": [{"subject_type": "asset", "subject_id": 4255, "role": "PRIMARY"}],
    "request_key": "11111111-1111-4111-8111-111111111111",
    "confirmed": True,
}


@pytest.mark.parametrize("subject_type", get_args(SubjectType))
def test_input_reuses_all_subject_types(subject_type):
    # The tool consumes domain enums rather than maintaining its own entity list.
    data = DataIssueCreateInput.model_validate(
        {
            **PAYLOAD,
            "subjects": [
                {"subject_type": subject_type, "subject_id": 1, "role": "PRIMARY"}
            ],
        }
    )
    assert data.subjects[0].subject_type == subject_type


@pytest.mark.parametrize(
    "field,value",
    [("category", value) for value in get_args(Category)]
    + [("severity", value) for value in get_args(Severity)],
)
def test_input_reuses_classifications(field, value):
    # Every existing intake category and severity remains available without translation.
    assert (
        getattr(DataIssueCreateInput.model_validate({**PAYLOAD, field: value}), field)
        == value
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmed": False},
        {"request_key": "not-a-uuid"},
        {"title": " "},
        {"description": ""},
        {"data_domain_id": 0},
        {"severity": "High"},
        {"category": "Data Quality"},
        {"created_by": 1},
        {"reporter_id": 1},
        {"assignee_id": 1},
        {"status": "CLOSED"},
        {"subjects": [{"subject_type": "data_asset", "subject_id": 1}]},
        {"subjects": [{"subject_type": "asset", "subject_id": 1, "role": "Primary"}]},
        {"subjects": [{"subject_type": "asset", "subject_id": 0}]},
    ],
)
def test_invalid_or_spoofed_fields_rejected(changes):
    # Strict intake fields prohibit caller identity/status spoofing and unsupported values.
    with pytest.raises(ValidationError):
        DataIssueCreateInput.model_validate({**PAYLOAD, **changes})


@pytest.mark.parametrize(
    "field", ["title", "description", "data_domain_id", "confirmed", "request_key"]
)
def test_required_inputs(field):
    # No caller-selected default silently resolves a missing accountable domain or intent.
    with pytest.raises(ValidationError):
        DataIssueCreateInput.model_validate(
            {k: v for k, v in PAYLOAD.items() if k != field}
        )


def test_registration_and_default_deny():
    # Discovery advertises one canonical mutation; neither discovery nor settings grants it automatically.
    tools = asyncio.run(mcp.get_tools())
    tool = tools["data_issue_create"]
    assert "create_data_issue" not in tools
    assert (
        tool.annotations
        and tool.annotations.read_only_hint is False
        and tool.annotations.idempotent_hint is True
    )
    assert tool.output_schema and "issue" in tool.output_schema["properties"]
    assert tool.description is not None
    for section in [
        "PURPOSE",
        "WHEN TO USE",
        "INPUTS",
        "OUTPUTS",
        "WORKS WITH",
        "WORKFLOW GUIDANCE",
        "LIMITATIONS",
    ]:
        assert section + ":" in tool.description
    rows = {row.name: row for row in list_tools(User(id=1, role="admin"))}
    option = rows[tool.name]
    assert (
        option.available
        and option.category == "workflows"
        and option.permission_type == "action"
    )
    assert option.required_roles == ["Steward", "Lead Data Steward"]
    agent = AgentPrincipal(1, 2, "Scoped", 12, "steward", frozenset())
    assert tool.name not in granted_tool_names(agent)
    with pytest.raises(HTTPException):
        require_tool(agent, tool.name, None)


@pytest.mark.parametrize(
    "role,domain,grants",
    [
        ("reader", 12, {"data_issue_create"}),
        ("steward", 11, {"data_issue_create"}),
        ("steward", 12, set()),
    ],
)
def test_service_rejects_unauthorized_agent_before_queries(role, domain, grants):
    # Invocation-time checks protect direct service calls as well as MCP middleware.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        service.report_issue(
            db,
            AgentPrincipal(1, 2, "Scoped", domain, role, frozenset(grants)),
            DataIssueCreateInput.model_validate(PAYLOAD),
        )
    assert error.value.status_code == 403
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_transport_errors_are_structured_and_do_not_echo_values(mcp_client):
    # Invalid source content is neither returned as diagnostics nor used as agent instructions.
    rejected = call(
        mcp_client,
        "data_issue_create",
        {**PAYLOAD, "severity": "SECRET-REJECTED-VALUE"},
    )
    assert rejected["isError"]
    text = rejected["content"][0]["text"]
    assert json.loads(text)["code"] == "invalid_input"
    assert "SECRET-REJECTED-VALUE" not in text
    anonymous = call(mcp_client, "data_issue_create", PAYLOAD)
    assert (
        anonymous["isError"]
        and json.loads(anonymous["content"][0]["text"])["code"]
        == "authentication_required"
    )
