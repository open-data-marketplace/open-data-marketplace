"""Actual production native adapters, persisted evidence and rollback-only isolated data."""

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from agents.tool_context import ToolContext
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.agent import conversations, read_tools, tools
from app.agent import service as agent_service
from app.agent.settings import AgentSettings
from app.assets.model import Asset, AssetType
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.core.database.session import engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue, DataIssueSubject
from app.glossaries.model import Glossary
from app.investigations import service as receipts
from app.investigations.contracts import InvestigationScope
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.investigations import test_investigations_mysql as investigation_fixtures
from tests.mcp.test_mcp_quality_issue_navigation_mysql import (
    quality_world as quality_world,
)
from tests.mcp.test_mcp_relationships_mysql import world as world

reuse_world = investigation_fixtures.world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)


def context(monkeypatch, sessions, owner, conversation, domain, admin=True):
    # Every service uses savepoints on one isolated outer transaction; no test commit escapes it.
    for module in (read_tools, tools, agent_service, conversations, receipts):
        monkeypatch.setattr(module, "SessionLocal", sessions)
    ctx = tools.AgentContext(
        RetrievalContext(principal_id=owner, is_administrator=admin),
        conversation,
        "isolated-native",
        AsyncMock(),
        AgentSettings(),
    )
    _, revision = receipts.load_or_create("general", conversation, owner)
    ctx.investigation = receipts.switch_scope(
        "general",
        conversation,
        owner,
        revision,
        InvestigationScope(domain_ids=[domain]),
    )[0]
    return ctx


@pytest.fixture
def native_world(quality_world, monkeypatch):
    w, assets, checks, runs, case = quality_world
    from tests.publication_fixture import publish_fixture

    # Native catalogue and maturity reads require an actual published Product, not a build draft.
    table_type = w.db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table_type is not None
    # Published native-read fixtures use governed physical outputs in the Product’s Data Domain.
    source = SourceSystem(
        code=f"native-{w.token}",
        name="Native fixture Source",
        source_type="mysql",
        data_domain_id=w.domain.id,
    )
    w.db.add(source)
    w.db.flush()
    for index, asset in enumerate(assets):
        asset.source_system_id = source.id
        asset.asset_type = table_type
        asset.external_qualified_name = f"mysql://native/{w.token}/table{index}"
        asset.metadata_json = {
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        }
    publish_fixture(w.db, w.product, actor=w.admin)
    sessions = sessionmaker(
        bind=w.db.connection(),
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    for module in (read_tools, tools, agent_service, conversations, receipts):
        monkeypatch.setattr(module, "SessionLocal", sessions)
    conversation = conversations.create(w.admin.id).id
    ctx = context(monkeypatch, sessions, w.admin.id, conversation, w.domain.id)
    return w, assets, checks, runs, case, ctx, sessions


async def invoke(ctx, name, arguments):
    # This is the real native SDK callback, never the test-only MCP bridge.
    tool = next(t for t in tools.tool_registry() if t.name == name)
    raw = json.dumps(arguments)
    wrapper = ToolContext(
        context=ctx, tool_name=name, tool_call_id="isolated", tool_arguments=raw
    )
    response = json.loads(await tool.on_invoke_tool(wrapper, raw))
    assert "error" not in response, response
    return response


def test_native_product_assets_checks_history_and_relationship_replay(native_world):
    w, assets, checks, _runs, _case, ctx, sessions = native_world

    from app.domains.model import Domain
    from app.source_systems.model import SourceSystem

    other = Domain(
        name=w.token + " related",
        description="Related evidence scope",
        functional_owner_id=w.admin.id,
    )
    w.db.add(other)
    w.db.flush()
    source = SourceSystem(
        code=w.token, name=w.token, source_type="synthetic", data_domain_id=other.id
    )
    w.db.add(source)
    w.db.flush()
    assets[0].source_system_id = source.id
    w.db.flush()
    assert other.id != w.domain.id

    async def run():
        detail = await invoke(ctx, "data_product_get", {"entity_id": w.product.id})
        asset_id = next(
            row["entity_id"]
            for row in detail["records"]
            if row.get("entity_type") == "data_asset"
        )
        assert asset_id == assets[0].id
        selected = await invoke(
            ctx, "data_quality_list_checks", {"input": {"data_asset_id": asset_id}}
        )
        check_id = selected["metadata"]["checks"]["items"][0]["id"]
        history = await invoke(
            ctx,
            "data_quality_get_check_history",
            {"input": {"data_quality_check_id": check_id, "limit": 1}},
        )
        assert check_id == checks[0].id and Decimal(
            history["metadata"]["history"]["items"][0]["measured_value"]
        ) == Decimal(23)
        assert history["metadata"]["history"]["has_more"]
        assert f"data_asset:{asset_id}" in ctx.sources
        assert ctx.investigation.explicit_scope.domain_ids == [w.domain.id]
        for ref in ctx.new_evidence_refs:
            assert receipts.evidence("general", ctx.conversation_id, ref, w.admin.id)
        reference = ctx.new_evidence_refs[0]
        # A changed linked-Asset label invalidates the saved observation without breaking protected membership.
        with sessions() as db, db.begin():
            db.get_one(Asset, asset_id).name = "Changed after evidence capture"
        with pytest.raises(HTTPException) as changed:
            receipts.evidence("general", ctx.conversation_id, reference, w.admin.id)
        assert changed.value.status_code == 409

    asyncio.run(run())


def test_native_cde_explicit_mapping_and_revoked_catalogue_evidence(
    native_world, monkeypatch
):
    w, assets, _checks, _runs, _case, _ctx, sessions = native_world
    from app.business_terms.schemas import BusinessTermCreate
    from app.business_terms.service import create_term

    linked = create_term(
        w.db,
        BusinessTermCreate(
            glossary_id=w.glossary.id,
            name=w.token + " CDE",
            definition="Synthetic published definition",
            status="published",
            business_term_owner_id=w.admin.id,
        ),
        w.admin,
        commit=False,
    )
    designation = CriticalDataElement(
        business_term_id=linked.id,
        data_domain_id=w.domain.id,
        criticality=Criticality.HIGH,
        justification="Synthetic explicit mapping",
        status=CDEStatus.APPROVED,
        created_by=w.admin.id,
        approved_by=w.admin.id,
        approved_at=datetime.now(),
    )
    w.db.add_all(
        [
            designation,
            BusinessTermAssetMapping(business_term_id=linked.id, asset_id=assets[0].id),
        ]
    )
    w.db.flush()
    conversation = conversations.create(w.reader.id).id
    ctx = context(monkeypatch, sessions, w.reader.id, conversation, w.domain.id, False)

    async def run():
        result = await invoke(ctx, "cde_search", {"input": {"query": w.token}})
        term_id = result["metadata"]["designations"]["items"][0]["business_term_id"]
        assert term_id == linked.id
        mapped = await invoke(ctx, "business_term_get", {"entity_id": term_id})
        assert (
            mapped["metadata"]["term"]["mapped_assets"][0]["asset_id"] == assets[0].id
        )
        assert (
            mapped["metadata"]["term"]["mapping_basis"]
            == "explicit_business_term_asset_mapping"
        )
        ref = ctx.new_evidence_refs[0]
        assert receipts.evidence("general", conversation, ref, w.reader.id)
        with sessions() as db, db.begin():
            db.execute(
                update(Glossary)
                .where(Glossary.id == w.glossary.id)
                .values(status="private")
            )
        with pytest.raises(HTTPException) as denied:
            receipts.evidence("general", conversation, ref, w.reader.id)
        assert denied.value.status_code == 404

    asyncio.run(run())


def test_native_issue_search_detail_and_authorized_subject(native_world):
    w, assets, _checks, _runs, _case, ctx, _sessions = native_world
    issue = DataIssue(
        title="Native synthetic",
        description="Observed concern",
        status="IN_PROGRESS",
        severity="critical",
        priority="high",
        origin="MANUAL",
        data_domain_id=w.domain.id,
        reporter_id=w.admin.id,
    )
    w.db.add(issue)
    w.db.flush()
    w.db.add(
        DataIssueSubject(issue_id=issue.id, role="AFFECTED", asset_id=assets[0].id)
    )
    w.db.flush()

    async def run():
        found = await invoke(
            ctx, "data_issue_search", {"input": {"severity": "critical"}}
        )
        identity = found["metadata"]["issues"]["items"][0]["id"]
        assert identity == issue.id and identity in ctx.known_issue_ids
        await invoke(ctx, "get_data_issue", {"issue_id": identity})
        await invoke(ctx, "data_asset_get", {"input": {"asset_id": assets[0].id}})
        assert (
            f"data_issue:{identity}" in ctx.sources
            and f"data_asset:{assets[0].id}" in ctx.sources
        )
        for ref in ctx.new_evidence_refs:
            assert receipts.evidence("general", ctx.conversation_id, ref, w.admin.id)

    asyncio.run(run())


def test_native_maturity_records_explanation_and_responsibility(native_world):
    w, _assets, _checks, _runs, _case, ctx, _sessions = native_world
    key = "data_products_without_business_terms"

    async def run():
        await invoke(
            ctx, "data_management_get_maturity", {"input": {"kpi_keys": [key]}}
        )
        records = await invoke(
            ctx, "data_management_list_maturity_records", {"input": {"kpi_key": key}}
        )
        identity = records["metadata"]["page"]["records"][0]["id"]
        explained = await invoke(
            ctx,
            "data_management_analyze_maturity_record",
            {"input": {"kpi_key": key, "entity_id": identity}},
        )
        assert explained["metadata"]["explanation"]["matches_numerator"]
        responsible = await invoke(
            ctx,
            "data_management_get_responsibilities",
            {
                "input": {
                    "entities": [{"entity_type": "data_product", "entity_id": identity}]
                }
            },
        )
        assert (
            responsible["metadata"]["responsibility"]["records"][0]["ownership_status"]
            == "assigned"
        )
        for ref in ctx.new_evidence_refs:
            assert receipts.evidence("general", ctx.conversation_id, ref, w.admin.id)
        assert ctx.investigation.explicit_scope.domain_ids == [w.domain.id]

    asyncio.run(run())


def test_native_size_one_records_and_direct_continuation_keep_scope(
    reuse_world, monkeypatch
):
    w = reuse_world
    ctx = context(monkeypatch, w.sessions, w.owner, w.conversation, w.domain)

    def joined_read():
        # Join the fixture's existing physical transaction before verifying its actual RR isolation.
        db = w.sessions()
        db.begin()
        return db

    monkeypatch.setattr(tools, "SessionLocal", joined_read)

    async def run():
        await invoke(
            ctx,
            "data_management_get_metric",
            {
                "metric_id": "data_product.registered_reuse_pct",
                "domain_ids": [w.domain],
                "include_enterprise_shared": False,
            },
        )
        first = await invoke(ctx, "show_shared_metric_records", {"page_size": 1})
        from uuid import UUID

        from app.agent import router

        with w.sessions() as db:
            user = db.get(User, w.owner)
            assert user is not None
            second = router.continue_investigation(
                UUID(w.conversation),
                UUID(first["metadata"]["continuation_ref"]),
                user,
                ctx.principal,
            )
        a, b = first["metadata"]["page"], second.page.model_dump(mode="json")
        assert second.evidence_id is not None
        assert len(a["records"]) == len(b["records"]) == 1
        assert a["records"][0]["entity_id"] != b["records"][0]["entity_id"]
        assert a["requested_domain_ids"] == b["requested_domain_ids"] == [w.domain]
        assert a["limit"] == b["limit"] == 1
        assert ctx.investigation.explicit_scope is not None
        assert ctx.investigation.explicit_scope.domain_ids == [w.domain]

    asyncio.run(run())
