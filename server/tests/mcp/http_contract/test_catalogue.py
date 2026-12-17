"""Reconcile discovery and authorization across the complete registered tool surface."""

import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path
from time import perf_counter

import pytest
from jsonschema import Draft202012Validator
from mcp.shared.exceptions import MCPError
from sqlalchemy import select

from app.audit.events import MAX_DESCRIPTION_CHARS
from app.audit.model import AuditRecord
from app.external_agents.permissions import READ_TOOLS, SUPPORTED_PERMISSIONS
from tests.external_applications.http_contract.support import Credential, status
from tests.mcp.test_mcp_contract_audit import VALID_INPUTS


def protected_error(result, expected):
    # Successful JSON-RPC delivery still carries an MCP tool execution failure.
    assert result.is_error
    error = json.loads(result.content[0].text)
    assert error["code"] == expected
    assert "fixture-marker" not in result.model_dump_json()


def test_catalogue_and_authorization_for_every_registered_tool(
    marketplace, api_database, record_property, caplog
):
    # The generated developer endpoint also describes tools confined to human sessions.
    reference = marketplace.admin.get("/developer/mcp-reference")
    status(reference, 200)
    record_property(
        "mcp_inventory", json.dumps(reference.json(), separators=(",", ":"))
    )
    inventory = {tool["name"]: tool for tool in reference.json()["tools"]}
    assert inventory.keys() == VALID_INPUTS.keys()
    settings = marketplace.admin.get("/admin/external-agent-tokens/tools")
    status(settings, 200)
    options = {permission["name"]: permission for permission in settings.json()}
    reviewed = json.loads(Path(__file__).with_name("permissions.json").read_text())
    observed = {
        name: {
            "callers": tool["supported_callers"],
            "permissions": {
                permission["name"]: [
                    permission["required_permissions"],
                    permission["required_roles"],
                ]
                for permission in tool["permissions"]
            },
        }
        for name, tool in inventory.items()
    }
    assert observed == reviewed
    for tool in inventory.values():
        for permission in tool["permissions"]:
            assert permission == options[permission["name"]]
    broad = marketplace.profiles["all"]
    registration = marketplace.admin.get("/admin/external-agents").json()
    assert set(
        next(
            row["permissions"]
            for row in registration
            if row["id"] == broad.application_id
        )
    ) == set(SUPPORTED_PERMISSIONS)
    with api_database() as db:
        receipt = db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "external_agent",
                AuditRecord.object_id == str(broad.application_id),
                AuditRecord.operation == "create",
            )
        ).one()
        assert (
            receipt.actor_kind == "user"
            and len(receipt.description) <= MAX_DESCRIPTION_CHARS
        )
        assert receipt.changes and "permissions" in json.dumps(receipt.changes)
        assert broad.token not in json.dumps(receipt.changes)

    marketplace.profiles["invalid"] = Credential(0, 0, "fixture-marker-invalid")
    marketplace.profiles["malformed"] = Credential(0, 0, "fixture-marker malformed")

    async def verify():
        async with AsyncExitStack() as stack:
            profiles = (
                "all",
                "none",
                "read",
                "narrow",
                "invalid",
                "malformed",
                "expired",
                "disabled",
                "revoked",
            )
            clients = {
                profile: await stack.enter_async_context(marketplace.connect(profile))
                for profile in profiles
            }
            anonymous = await stack.enter_async_context(marketplace.connect())
            start = perf_counter()
            discovered = await clients["all"].list_tools()
            record_property("tool_list_seconds", perf_counter() - start)
            authorized = {
                name
                for name, tool in inventory.items()
                if "external_agent" in tool["supported_callers"]
            }
            assert {tool.name for tool in discovered} == authorized
            assert len(discovered) == len(authorized)
            assert not await clients["none"].list_tools()
            assert [tool.name for tool in await clients["narrow"].list_tools()] == [
                "use_case_get"
            ]
            read = {tool.name for tool in await clients["read"].list_tools()}
            assert read == set(READ_TOOLS)
            for profile in ("invalid", "malformed", "expired", "disabled", "revoked"):
                with pytest.raises(MCPError) as error:
                    await clients[profile].list_tools()
                assert error.value.code == -32600
            # Public anonymous descriptions contain registered contracts; execution authenticates independently.
            assert {
                tool.name for tool in await anonymous.list_tools()
            } == inventory.keys()

            for name in sorted(inventory):
                sample = {"input": VALID_INPUTS[name]}
                for profile in ("none", "narrow", "read", "all"):
                    visible = {
                        "none": set(),
                        "narrow": {"use_case_get"},
                        "read": read,
                        "all": authorized,
                    }[profile]
                    if name not in visible:
                        with pytest.raises(MCPError) as error:
                            await clients[profile].call_tool_mcp(name, sample)
                        assert error.value.code == -32602
                for profile in (
                    "invalid",
                    "malformed",
                    "expired",
                    "disabled",
                    "revoked",
                ):
                    protected_error(
                        await clients[profile].call_tool_mcp(name, sample),
                        "authentication_required",
                    )
                protected_error(
                    await anonymous.call_tool_mcp(name, sample),
                    "authentication_required",
                )
                record_property("mcp_denial", name)

            for tool in discovered:
                declared = inventory[tool.name]
                assert tool.input_schema == declared["input_schema"]
                assert tool.output_schema == declared["output_schema"]
                assert tool.annotations is not None
                assert (
                    tool.annotations.model_dump(
                        mode="json", by_alias=True, exclude_none=True
                    )
                    == declared["annotations"]
                )
                assert tool.description and declared["description"] in tool.description
                Draft202012Validator.check_schema(tool.input_schema)
                Draft202012Validator(tool.input_schema).validate(
                    {"input": VALID_INPUTS[tool.name]}
                )
                assert tool.output_schema is not None
                Draft202012Validator.check_schema(tool.output_schema)
                for invalid in (
                    {},
                    {"input": [], "fixture-marker": True},
                    {"input": "fixture-marker"},
                ):
                    protected_error(
                        await clients["all"].call_tool_mcp(tool.name, invalid),
                        "invalid_input",
                    )
                record_property("mcp_access", tool.name)

    asyncio.run(verify())
    # Real bearer values from every lifecycle state must stay out of request and SDK diagnostics.
    for profile in (
        "all",
        "read",
        "none",
        "narrow",
        "foreign",
        "revoked",
        "disabled",
        "expired",
    ):
        assert marketplace.profiles[profile].token not in caplog.text
