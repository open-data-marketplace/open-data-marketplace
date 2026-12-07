"""Governance gap contracts describe current metadata omissions without granting edits."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from starlette.requests import Request

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import require_tool
from app.mcp import governance_gaps as gaps
from app.mcp import service, tools


@pytest.mark.parametrize(
    "values",
    [
        dict(entity_types=[]),
        dict(entity_types=["user"]),
        dict(gap_types=[]),
        dict(gap_types=["not_certified"]),
        dict(query=" \n"),
        dict(limit=51),
        dict(offset=10001),
        dict(domain_id=1),
        dict(role="admin"),
    ],
)
def test_gap_inputs_reject_unknown_rules_and_authority(values):
    # The tool checks defined metadata fields; it does not infer policy from arbitrary quality labels.
    with pytest.raises(ValidationError):
        gaps.FindGovernanceGapsInput.model_validate(values)


def test_missing_owner_sql_uses_inheritance_and_terminates_cycles():
    # Root/ancestor deduplication ends cycles and only containment conveys ownership.
    statement = gaps._projection(
        "data_asset",
        gaps.FindGovernanceGapsInput(gap_types=["missing_owner"]),
        {"missing_owner"},
    )
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "WITH RECURSIVE" in sql and " UNION SELECT " in sql
    assert "asset_relationship_type.code = 'contains'" in sql
    assert "asset.data_owner_id IS NULL" in sql
    assert "governance_owned_assets.root_id IS NULL" in sql
    assert "data_flow" not in sql


def test_governance_tool_is_global_read_only_default_deny_and_uses_shared_audit_boundary(
    monkeypatch,
):
    # A separate explicit grant controls this global read and inputs never carry a caller or domain role.
    tool = asyncio.run(tools.mcp.get_tools())["data_management_list_governance_gaps"]
    assert isinstance(tool, FunctionTool)
    assert tool.annotations is not None and tool.annotations.read_only_hint
    granted = AgentPrincipal(
        1,
        2,
        "Governance",
        3,
        "reader",
        frozenset({"data_management_list_governance_gaps"}),
    )
    require_tool(granted, "data_management_list_governance_gaps", None)
    with pytest.raises(HTTPException):
        require_tool(
            AgentPrincipal(1, 2, "Other", 3, "reader", frozenset()),
            "data_management_list_governance_gaps",
            None,
        )
    db = MagicMock()
    operation = MagicMock(return_value="result")
    monkeypatch.setattr(gaps, "find_governance_gaps", operation)
    boundary = MagicMock(
        side_effect=lambda _cookie, operation, *_auth, **_context: operation(
            db, granted
        )
    )
    monkeypatch.setattr(service, "run_authenticated", boundary)
    data = gaps.FindGovernanceGapsInput()
    result = asyncio.run(tool.fn(data, Request({"type": "http", "headers": []})))
    assert result == "result"
    operation.assert_called_once_with(data, db, granted)
    assert (
        boundary.call_args.kwargs["tool_name"] == "data_management_list_governance_gaps"
    )


def test_private_glossary_checks_have_no_domain_or_visibility_predicate():
    # Private glossary gaps are intentionally discoverable under the newly granted global read.
    statement = gaps._projection(
        "glossary", gaps.FindGovernanceGapsInput(), {"missing_description"}
    )
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "regexp_like" in sql and "[^[:space:]]" in sql
    assert "glossary.status" not in sql and "domain.id IN" not in sql
