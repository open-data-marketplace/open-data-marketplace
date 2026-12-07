"""CDE MCP inputs and grants extend existing authentication and Settings catalogues."""

import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import GLOBAL_READ_TOOLS, READ_TOOLS, require_tool
from app.external_agents.router import list_tools
from app.mcp.schemas import SearchCriticalDataElementsInput
from app.mcp.tools import mcp
from app.search.service import _statement
from app.users.model import User


def principal(granted=True):
    # A domain reader receives only the exact tool explicitly allowed by an administrator.
    return AgentPrincipal(
        1,
        2,
        "CDE reader",
        3,
        "reader",
        frozenset({"cde_search"}) if granted else frozenset(),
    )


@pytest.mark.parametrize(
    "data",
    [
        {"query": " "},
        {"query": "Customer", "limit": 0},
        {"query": "Customer", "limit": 501},
        {"query": "Customer", "offset": -1},
        {"query": "Customer", "domain_ids": [0]},
        {"query": "Customer", "statuses": ["published"]},
        {"query": "Customer", "role": "admin"},
    ],
)
def test_invalid_cde_search_is_rejected(data):
    # Clients cannot request unbounded scans or submit authority/lifecycle writes through search.
    with pytest.raises(ValidationError):
        SearchCriticalDataElementsInput.model_validate(data)


def test_cde_search_registration_catalogue_and_default_deny():
    # MCP discovery and the Settings allow-list describe the same independently granted read tool.
    tool = asyncio.run(mcp.get_tools())["cde_search"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint and not tool.annotations.destructive_hint
    assert "cde_search" in READ_TOOLS
    assert "cde_search" not in GLOBAL_READ_TOOLS
    option = next(
        item
        for item in list_tools(User(id=1, role="admin"))
        if item.name == "cde_search"
    )
    assert option.available and "Enterprise" in option.description
    require_tool(principal(), "cde_search", None)
    with pytest.raises(HTTPException) as error:
        require_tool(principal(False), "cde_search", None)
    assert error.value.status_code == 403
    with pytest.raises(HTTPException):
        list_tools(User(id=2, role="guest"))


def test_agent_cde_query_enforces_designation_scope_and_term_privacy():
    # A Term in the assigned domain does not expose enterprise or foreign-domain designations.
    statement = _statement("critical_data_element", "Customer", principal())
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "critical_data_elements.data_domain_id = 3" in sql
    assert "glossary.status = 'public'" in sql
