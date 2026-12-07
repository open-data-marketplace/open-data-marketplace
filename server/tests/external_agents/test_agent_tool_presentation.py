"""The settings catalog describes grants without becoming an authorization mechanism."""

import asyncio
from collections import Counter

import pytest
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from pydantic import ValidationError

from app.external_agents.permissions import SUPPORTED_PERMISSIONS
from app.external_agents.router import list_tools
from app.external_agents.schemas import AgentConfiguration
from app.external_agents.tool_presentation import present
from app.mcp.tools import mcp
from app.users.model import User


def test_complete_catalog_classifies_each_registered_operation_and_grant():
    # Separate permission rows preserve prepare/submit while still representing every public operation.
    registry = asyncio.run(mcp.get_tools())
    rows = list_tools(User(id=1, role="admin"))
    assert len(rows) == len({row.name for row in rows})
    assert {row.source_tool for row in rows if row.source_tool} == set(registry)
    assert {row.name for row in rows if row.available} == set(SUPPORTED_PERMISSIONS)
    assert all(row.category != "other" for row in rows)
    for row in rows:
        if row.source_tool:
            annotations = registry[row.source_tool].annotations
            assert annotations is not None
            assert row.permission_type == (
                "read" if annotations.read_only_hint else "action"
            )
        if not row.available:
            assert row.name not in SUPPORTED_PERMISSIONS and row.restrictions
    assert Counter(row.permission_type for row in rows)["unclassified"] == 0


def test_scopes_and_action_authority_are_not_inferred_from_labels():
    # Public catalogue reads, scoped check navigation and caller-owned history have different boundaries.
    options = {row.name: row for row in list_tools(User(id=1, role="admin"))}
    assert options["data_asset_get"].scope == "all_domains"
    assert options["data_quality_list_checks"].scope == "assigned_domain"
    assert options["data_product_list_access_requests"].scope == "own_requests"
    assert options["cde_search"].scope == "restricted"
    assert options["use_case_create"].required_roles == ["Steward", "Lead Data Steward"]
    for suffix in ["prepare", "submit"]:
        row = options[f"data_product_execute_access_request.{suffix}"]
        assert row.permission_type == "action" and row.available
        assert row.required_permissions == [row.name]
    for name in ["data_issue_get", "data_issue_search"]:
        assert options[name].available is False
        with pytest.raises(ValidationError):
            AgentConfiguration(
                name="Test",
                description="Not a new grant",
                domain_id=1,
                permissions=[name],
            )


def test_new_or_unclassified_tools_never_acquire_an_implicit_grant():
    # Even a future registered callable is reference-only until its backend grant is explicitly supported.
    def future_tool() -> str:
        """Synthetic future capability without reviewed annotations."""
        return "unused"

    tool = FunctionTool.from_function(future_tool, name="future_unknown")
    rows = present([], {tool.name: tool})
    row = next(row for row in rows if row.name == tool.name)
    assert row.category == "other" and row.permission_type == "unclassified"
    assert row.available is False


def test_catalog_is_admin_only():
    # Presentation metadata does not make any grant catalogue public to a Guest.
    with pytest.raises(HTTPException) as error:
        list_tools(User(id=2, role="guest"))
    assert error.value.status_code == 403


def test_supported_but_unregistered_tools_are_not_selectable():
    # A stale grant definition cannot make a missing implementation appear usable.
    from app.external_agents.schemas import AgentToolOption

    rows = present(
        [
            AgentToolOption(
                name="data_product_get",
                label="Product",
                description="Stale",
                available=True,
            )
        ],
        {},
    )
    assert (
        next(row for row in rows if row.name == "data_product_get").available is False
    )


def test_browser_catalog_fixture_matches_current_metadata():
    # Visual tests use the full authoritative catalog, rather than a guessed frontend classification.
    import json
    from pathlib import Path

    fixture = (
        Path(__file__).resolve().parents[3]
        / "client/e2e/fixtures/mcp-permission-catalog.json"
    )
    assert json.loads(fixture.read_text()) == [
        row.model_dump(mode="json") for row in list_tools(User(id=1, role="admin"))
    ]
