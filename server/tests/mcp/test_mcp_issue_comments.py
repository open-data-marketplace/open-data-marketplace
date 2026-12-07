"""Contracts and trusted intent for one shared, attributed Data Issue comment operation."""

import asyncio
import json
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.agent.tools import tool_registry
from app.authorization.principal import AgentPrincipal
from app.comments import service
from app.comments.schemas import CommentCreate
from app.external_agents.router import list_tools
from app.mcp import runtime
from app.mcp.naming import TOOL_ACTION_EXCEPTIONS, canonical_name
from app.mcp.tools import mcp
from app.mcp.tools.data_issue_add_comment import DataIssueAddCommentInput
from app.users.model import User
from tests.mcp.test_mcp_contract_audit import call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

INPUT = {
    "data_issue_id": 15,
    "body": "Investigation confirmed missing identifiers.",
    "confirmed": True,
    "request_key": "11111111-1111-4111-8111-111111111111",
}


@pytest.mark.parametrize(
    "updates",
    [
        {"author_id": 1},
        {"author_agent_id": 1},
        {"author_name": "Administrator"},
        {"user_id": 1},
        {"body": " "},
        {"body": "x" * 5001},
        {"body": "\x00"},
        {"confirmed": False},
        {"parent_id": 0},
        {"data_issue_id": -1},
        {"request_key": "invalid"},
    ],
)
def test_caller_cannot_choose_authorship_or_invalid_content(updates):
    # The actor is authentication data; the model schema accepts only intended comment content.
    with pytest.raises(ValidationError):
        DataIssueAddCommentInput.model_validate({**INPUT, **updates})


@pytest.mark.parametrize("field", ["data_issue_id", "body", "confirmed", "request_key"])
def test_required_mutation_controls(field):
    # Uncertain completion always has a stable retry identity and affirmative intent.
    with pytest.raises(ValidationError):
        DataIssueAddCommentInput.model_validate(
            {k: v for k, v in INPUT.items() if k != field}
        )


def test_registration_and_settings_are_explicit_mutation():
    # Posting is an explicit external grant and is absent from the built-in assistant.
    tools = asyncio.run(mcp.get_tools())
    tool = tools["data_issue_add_comment"]
    assert (
        canonical_name(tool.name) == tool.name
        and TOOL_ACTION_EXCEPTIONS[tool.name] == "add"
    )
    assert (
        tool.annotations
        and tool.annotations.read_only_hint is False
        and tool.annotations.idempotent_hint is True
    )
    assert tool.output_schema and "comment" in tool.output_schema["properties"]
    assert "author_id" not in tool.parameters["properties"]["input"]["properties"]
    assert tool.description and all(
        label + ":" in tool.description
        for label in [
            "PURPOSE",
            "WHEN TO USE",
            "INPUTS",
            "OUTPUTS",
            "WORKS WITH",
            "WORKFLOW GUIDANCE",
            "LIMITATIONS",
        ]
    )
    assert tool.name not in {native.name for native in tool_registry()}
    option = next(
        row for row in list_tools(User(id=1, role="admin")) if row.name == tool.name
    )
    assert (
        option.available
        and option.category == "workflows"
        and option.permission_type == "action"
    )
    assert option.required_roles == ["Steward", "Lead Data Steward"]


@pytest.mark.parametrize("actor", [None, object()])
def test_missing_or_ambiguous_service_author_fails_closed(actor):
    # There is no fallback User, administrator or configured issuer identity.
    db = MagicMock()
    with pytest.raises(HTTPException):
        service.create_comment(
            db, actor, "data_issue", 15, CommentCreate(body="Reviewed")
        )
    db.add.assert_not_called()


def test_ungranted_agent_fails_before_persistence():
    # An enabled identity still needs this separately granted mutation.
    db = MagicMock()
    with pytest.raises(HTTPException):
        service.create_comment(
            db,
            AgentPrincipal(1, 2, "Reporter", 3, "steward", frozenset()),
            "data_issue",
            15,
            CommentCreate(body="Reviewed"),
        )
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_transport_errors_are_typed_without_sensitive_echo(mcp_client):
    # Both syntactic validation and authentication use the established safe MCP isError response.
    invalid = call(
        mcp_client,
        "data_issue_add_comment",
        {**INPUT, "author_name": "SECRET-REJECTED-AUTHOR"},
    )
    assert invalid["isError"] and "SECRET-REJECTED-AUTHOR" not in str(invalid)
    assert json.loads(invalid["content"][0]["text"])["code"] == "invalid_input"
    unauthenticated = call(mcp_client, "data_issue_add_comment", INPUT)
    assert (
        unauthenticated["isError"]
        and json.loads(unauthenticated["content"][0]["text"])["code"]
        == "authentication_required"
    )
    assert "data_issue_add_comment" in asyncio.run(runtime.mcp.get_tools())
