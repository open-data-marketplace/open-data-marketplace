"""Mounted MCP lineage checks real PostgreSQL scope, ownership and mutation receipts."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_agents.catalogue import reference
from app.external_agents.model import ExternalAgent
from app.external_agents.permissions import (
    LINEAGE_READ_PREREQUISITES,
    LINEAGE_WRITE_TOOLS,
)
from app.mcp.tools import mcp
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from tests.mcp.test_glossary_authoring import invoke, problem
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, negotiate
from tests.mcp.test_search_pool_postgresql import world as world

SAVE, RETRACT = LINEAGE_WRITE_TOOLS


@pytest.fixture
def graph(world, mounted_client):
    # Unlinked Assets exercise API write eligibility independently from Product-scoped legacy reads.
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = [*LINEAGE_READ_PREREQUISITES, *LINEAGE_WRITE_TOOLS]
        foreign = Domain(
            name="Foreign lineage", description="", functional_owner_id=world.human_id
        )
        sources = [
            SourceSystem(code=f"lineage-{i}", name=f"Source {i}", source_type="mysql")
            for i in range(2)
        ]
        db.add_all([foreign, *sources])
        db.flush()
        kinds = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        flow = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "data_flow"
            )
        ).one()
        assets = {}
        for label, domain, owner, kind, source in (
            ("source", agent.domain_id, None, "table", sources[0]),
            ("target", agent.domain_id, None, "table", sources[0]),
            ("fallback", None, world.human_id, "table", sources[0]),
            ("unassigned", None, None, "table", sources[0]),
            ("foreign", foreign.id, world.human_id, "table", sources[0]),
            ("column", agent.domain_id, None, "column", sources[0]),
        ):
            row = Asset(
                name=label,
                asset_type_id=kinds[kind],
                source_system_id=source.id,
                external_qualified_name=f"Finance.Lineage.{label}",
                data_domain_id=domain,
                data_owner_id=owner,
                data_owner_since=datetime.now(UTC).replace(tzinfo=None)
                if owner
                else None,
                origin="manual",
                status="active",
            )
            db.add(row)
            assets[label] = row
        db.flush()
        data = SimpleNamespace(
            assets=assets, flow=flow, domain=agent.domain_id, sources=sources
        )
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    return data


def save(client, graph, **overrides):
    # Use canonical Asset IDs by default while allowing either endpoint to supply another locator.
    body = {
        "source": {"asset_id": graph.assets["source"].id},
        "target": {"asset_id": graph.assets["target"].id},
        "description": "Reviewed dependency",
        "confirmed": True,
    }
    return invoke(client, SAVE, **(body | overrides))


def test_mixed_selectors_share_one_directed_edge_and_agent_audit(
    world, mounted_client, graph
):
    # All four combinations and corroborating selectors resolve to the same receipt.
    source, target = (graph.assets[key] for key in ("source", "target"))
    first = None
    for source_locator in (
        {"asset_id": source.id},
        {"qualified_name": source.external_qualified_name},
    ):
        for target_locator in (
            {"asset_id": target.id},
            {"qualified_name": target.external_qualified_name},
        ):
            response = save(
                mounted_client, graph, source=source_locator, target=target_locator
            )
            saved = response["result"]["structuredContent"]
            first = first or saved
            assert saved == first
    assert first is not None
    assert first["source"]["id"] == source.id and first["target"]["id"] == target.id
    assert first["agent_id"] == world.agent_id and "application_id" not in first
    changed = save(
        mounted_client,
        graph,
        source={
            "asset_id": source.id,
            "qualified_name": source.external_qualified_name,
            "source_system_id": source.source_system_id,
        },
        description="Replacement",
        transformation={"type": "SQL", "description": "Aggregate reviewed balances"},
    )["result"]["structuredContent"]
    assert changed["id"] == first["id"] and changed["description"] == "Replacement"
    assert changed["transformation"]["type"] == "SQL"
    assert (
        save(mounted_client, graph)["result"]["structuredContent"]["transformation"]
        is None
    )
    with world.sessions() as db:
        edge = db.scalars(select(AssetRelationship)).one()
        assert edge.source_asset_id == source.id and edge.target_asset_id == target.id
        assert edge.metadata_json == {
            "origin": "external_agent",
            "agent_id": world.agent_id,
            "description": "Reviewed dependency",
            "transformation": None,
        }
        audit = list(
            db.scalars(
                select(AuditRecord).where(
                    AuditRecord.object_type == "asset_relationship",
                    AuditRecord.object_id == str(first["id"]),
                )
            )
        )
        assert audit and all(
            row.agent_id == world.agent_id and row.application_id is None
            for row in audit
        )


def test_exact_domain_fallback_and_existing_read_scope(world, mounted_client, graph):
    # Exact domain and fallback apply to both sides; even a same-domain owner cannot override a foreign assignment.
    for label in ("foreign", "unassigned"):
        asset = graph.assets[label]
        for side in ("source", "target"):
            for selector in (
                {"asset_id": asset.id},
                {"qualified_name": asset.external_qualified_name},
            ):
                assert (
                    problem(save(mounted_client, graph, **{side: selector}))["code"]
                    == "not_found_or_forbidden"
                )
    assert (
        problem(
            save(mounted_client, graph, target={"asset_id": graph.assets["column"].id})
        )["code"]
        == "invalid_input"
    )
    fallback = graph.assets["fallback"]
    saved = save(
        mounted_client,
        graph,
        source={"qualified_name": fallback.external_qualified_name},
    )["result"]["structuredContent"]
    assert saved["source"]["id"] == fallback.id
    assert (
        problem(invoke(mounted_client, "data_asset_get_lineage", asset_id=fallback.id))[
            "code"
        ]
        == "not_found_or_forbidden"
    )
    with world.sessions.begin() as db:
        row = db.get_one(Asset, fallback.id)
        assert row.data_domain_id is None and row.data_owner_id == world.human_id
        row.data_owner_id = None
        row.data_owner_since = None
    assert (
        problem(invoke(mounted_client, RETRACT, edge_id=saved["id"], confirmed=True))[
            "code"
        ]
        == "not_found_or_forbidden"
    )


def test_both_selectors_must_agree_and_names_require_source_disambiguation(
    world, mounted_client, graph
):
    # A locator never silently falls back after spelling, case, ID or Source mismatch.
    source, target = (graph.assets[key] for key in ("source", "target"))
    for selector in (
        {"asset_id": source.id, "qualified_name": target.external_qualified_name},
        {"qualified_name": source.external_qualified_name.lower()},
        {"asset_id": source.id, "source_system_id": graph.sources[1].id},
    ):
        assert (
            problem(save(mounted_client, graph, source=selector))["code"]
            == "not_found_or_forbidden"
        )
    with world.sessions.begin() as db:
        db.add(
            Asset(
                name="duplicate exact name",
                asset_type_id=source.asset_type_id,
                source_system_id=graph.sources[1].id,
                external_qualified_name=source.external_qualified_name,
                data_domain_id=graph.domain,
                origin="manual",
                status="active",
            )
        )
    assert (
        problem(
            save(
                mounted_client,
                graph,
                source={"qualified_name": source.external_qualified_name},
            )
        )["code"]
        == "changed"
    )
    saved = save(
        mounted_client,
        graph,
        source={
            "qualified_name": source.external_qualified_name,
            "source_system_id": source.source_system_id,
        },
    )["result"]["structuredContent"]
    assert saved["source"]["id"] == source.id


def test_retraction_respects_grants_and_retained_provider_evidence(
    world, mounted_client, graph
):
    # A successful save does not grant retraction; provider evidence also independently blocks it.
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            *LINEAGE_READ_PREREQUISITES,
            SAVE,
        ]
    saved = save(mounted_client, graph)["result"]["structuredContent"]
    edge_id = saved["id"]
    assert (
        invoke(mounted_client, RETRACT, edge_id=edge_id, confirmed=True)["error"][
            "code"
        ]
        == -32602
    )
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            *LINEAGE_READ_PREREQUISITES,
            RETRACT,
        ]
        run = SourceSystemSyncRun(
            source_system_id=graph.sources[0].id, trigger_type="api", status="succeeded"
        )
        db.add(run)
        db.flush()
        now = datetime.now(UTC).replace(tzinfo=None)
        observation = SourceLineageObservation(
            source_system_id=run.source_system_id,
            provider="fixture",
            observation_key=uuid4().hex,
            relationship_id=edge_id,
            upstream_asset_id=saved["source"]["id"],
            downstream_asset_id=saved["target"]["id"],
            first_seen_at=now,
            last_seen_at=now,
            first_run_id=run.id,
            last_run_id=run.id,
            coverage="partial",
        )
        db.add(observation)
        db.flush()
    assert save(mounted_client, graph)["error"]["code"] == -32602
    assert (
        problem(invoke(mounted_client, RETRACT, edge_id=edge_id, confirmed=True))[
            "code"
        ]
        == "changed"
    )
    with world.sessions.begin() as db:
        db.delete(db.get_one(SourceLineageObservation, observation.id))
    assert invoke(mounted_client, RETRACT, edge_id=edge_id, confirmed=True)["result"][
        "structuredContent"
    ] == {"edge_id": edge_id, "deleted": True}
    with world.sessions() as db:
        assert db.get(AssetRelationship, edge_id) is None
        assert all(
            db.get(Asset, saved[side]["id"]) is not None
            for side in ("source", "target")
        )


@pytest.mark.parametrize(
    "origin", ["manual", "source_lineage", "external_application", "external_agent"]
)
def test_other_producer_edges_cannot_be_adopted_or_retracted(
    world, mounted_client, graph, origin
):
    # Producer kind is part of authority, including an application with the same numeric ID.
    metadata = {
        "origin": origin,
        "application_id": world.agent_id,
        "agent_id": world.agent_id + 1,
    }
    with world.sessions.begin() as db:
        edge = AssetRelationship(
            source_asset_id=graph.assets["source"].id,
            target_asset_id=graph.assets["target"].id,
            relationship_type_id=graph.flow,
            metadata_json=metadata,
        )
        db.add(edge)
        db.flush()
    assert problem(save(mounted_client, graph))["code"] == "changed"
    assert (
        problem(invoke(mounted_client, RETRACT, edge_id=edge.id, confirmed=True))[
            "code"
        ]
        == "not_found_or_forbidden"
    )
    with world.sessions() as db:
        assert db.get_one(AssetRelationship, edge.id).metadata_json == metadata


def test_lineage_mutation_checks_prerequisites_contributions_and_confirmation(
    world, mounted_client, graph
):
    # No write is allowed via a read-only agent, a human session, or an incomplete grant combination.
    for grants in (
        (SAVE, RETRACT, "data_asset_get_lineage"),
        (SAVE, RETRACT, "data_asset_get"),
    ):
        with world.sessions.begin() as db:
            db.get_one(ExternalAgent, world.agent_id).permissions = list(grants)
        assert problem(save(mounted_client, graph))["code"] == "not_found_or_forbidden"
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            *LINEAGE_READ_PREREQUISITES,
            *LINEAGE_WRITE_TOOLS,
        ]
        settings = db.get(DomainFeatureScope, graph.domain) or DomainFeatureScope(
            domain_id=graph.domain
        )
        settings.catalogue_foundation_enabled = False
        db.add(settings)
    assert (
        problem(save(mounted_client, graph))["code"] == "domain_contribution_disabled"
    )
    with world.sessions.begin() as db:
        db.get_one(DomainFeatureScope, graph.domain).catalogue_foundation_enabled = True
    assert (
        problem(save(mounted_client, graph, confirmed=False))["code"] == "invalid_input"
    )
    mounted_client.headers.pop("Authorization")
    mounted_client.headers["Origin"] = ORIGIN
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    assert problem(save(mounted_client, graph))["code"] == "not_found_or_forbidden"
    with world.sessions() as db:
        assert db.scalars(select(AssetRelationship)).first() is None


def test_generated_reference_surfaces_separate_external_agent_write_grants():
    # The developer portal shares real selectors and prerequisites with execution and Settings.
    tools = {tool.name: tool for tool in reference(asyncio.run(mcp.get_tools())).tools}
    for name in LINEAGE_WRITE_TOOLS:
        tool = tools[name]
        assert tool.supported_callers == ["external_agent"]
        assert tool.annotations["readOnlyHint"] is False
        assert len(tool.permissions) == 1
        grant = tool.permissions[0]
        assert grant.action == "write"
        assert set(grant.required_permissions) == {name, *LINEAGE_READ_PREREQUISITES}
        assert (
            "unassigned" in grant.scope_policy
            and "confirmed=true" in grant.confirmation
        )
    assert tools["data_asset_get_lineage"].annotations["readOnlyHint"] is True
