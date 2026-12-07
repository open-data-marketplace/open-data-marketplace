"""Independent agents discover only the MCP tools an administrator granted them."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from mcp.shared.exceptions import MCPError

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import granted_tool_names
from app.mcp import runtime as tools


def agent(*permissions: str) -> AgentPrincipal:
    # A minimal configured agent whose only relevant attribute is its grant set.
    return AgentPrincipal(1, 1, "Demo agent", 1, "reader", frozenset(permissions))


def test_grants_map_actions_to_their_tool_and_ignore_unknown_permissions():
    # A request action grant advertises the request tool; stale or unknown grants advertise nothing.
    assert granted_tool_names(
        agent(
            "data_management_search",
            "use_case_create",
            "data_product_execute_access_request.prepare",
            "retired_tool",
        )
    ) == {
        "data_management_search",
        "use_case_create",
        "data_product_execute_access_request",
    }
    assert granted_tool_names(agent()) == frozenset()


def listing(monkeypatch: pytest.MonkeyPatch, authorization: str | None, grants: Any):
    # Run the middleware against the real registered catalogue with a stubbed HTTP request.
    catalogue = list(asyncio.run(tools.mcp.get_tools()).values())

    async def call_next(_context: object) -> list[Any]:
        return catalogue

    headers = {} if authorization is None else {"authorization": authorization}
    monkeypatch.setattr(
        tools, "get_http_request", lambda: SimpleNamespace(headers=headers, cookies={})
    )

    def resolve(value: str | None) -> frozenset[str] | None:
        assert value == authorization
        if isinstance(grants, Exception):
            raise grants
        return grants

    monkeypatch.setattr(tools.service, "agent_tool_grants", resolve)
    # This tool-visibility unit test substitutes credential/policy storage; policy tests exercise live role decisions.
    monkeypatch.setattr(
        tools.service,
        "catalog_relationship_grants",
        lambda _cookie, _authorization, names, _analytical: (
            frozenset(names) if grants is None else grants
        ),
    )
    result = asyncio.run(
        tools.GrantedToolVisibility().on_list_tools(
            SimpleNamespace(),  # type: ignore[arg-type]
            call_next,  # type: ignore[arg-type]
        )
    )
    return catalogue, [tool.name for tool in result]


def test_agent_credential_lists_only_granted_tools(monkeypatch):
    _catalogue, names = listing(
        monkeypatch,
        "Bearer agent",
        frozenset({"data_product_get", "data_product_execute_access_request"}),
    )
    assert sorted(names) == sorted(
        ["data_product_get", "data_product_execute_access_request"]
    )


def test_human_and_anonymous_discovery_keep_the_full_catalogue(monkeypatch):
    catalogue, names = listing(monkeypatch, None, None)
    assert names == [tool.name for tool in catalogue]


def test_inactive_agent_credential_discovers_nothing(monkeypatch):
    with pytest.raises(MCPError, match="Authentication is required"):
        listing(monkeypatch, "Bearer revoked", HTTPException(401, "inactive"))


def test_in_process_listing_without_http_request_is_unfiltered(monkeypatch):
    catalogue = ["tool"]

    def no_request() -> None:
        raise RuntimeError("No active HTTP request found.")

    async def call_next(_context: object) -> list[str]:
        return catalogue

    monkeypatch.setattr(tools, "get_http_request", no_request)
    assert (
        asyncio.run(
            tools.GrantedToolVisibility().on_list_tools(
                SimpleNamespace(),  # type: ignore[arg-type]
                call_next,  # type: ignore[arg-type]
            )
        )
        == catalogue
    )
