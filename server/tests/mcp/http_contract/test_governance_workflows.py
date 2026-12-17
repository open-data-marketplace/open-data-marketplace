"""Exercise domain-owned Assets, lineage, Terms and Issues over real MCP."""

import asyncio
from datetime import datetime
from uuid import uuid4

import httpx
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetType
from app.audit.model import AuditRecord
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.data_issues.model import DataIssue, DataIssueEvent
from app.data_quality.model import DataQualityCheck
from app.external_agents.model import AgentInvocation
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from tests.external_applications.http_contract.conftest import register
from tests.external_applications.http_contract.support import status
from tests.mcp.http_contract.results import Tools


def owned_assets(api_database, domain, foreign):
    # Keep one foreign Asset independently of the two same-domain lineage endpoints.
    with api_database.begin() as db:
        asset_type = db.scalars(
            select(AssetType.id).where(AssetType.code == "table")
        ).one()
        systems = [
            SourceSystem(
                code=f"mcp_http_{scope.id}",
                name=f"Fixture {scope.name}",
                source_type="mysql",
                data_domain_id=scope.id,
            )
            for scope in (domain, foreign)
        ]
        db.add_all(systems)
        db.flush()
        assets = [
            Asset(
                name=name,
                asset_type_id=asset_type,
                external_qualified_name=f"{systems[index].code}.{name}",
                source_system_id=systems[index].id,
                origin="discovered",
                status="active",
            )
            for name, index in (("Accounts", 0), ("DailySummary", 0), ("Private", 1))
        ]
        db.add_all(assets)
        db.flush()
    return assets


def test_asset_quality_lineage_and_rest_parity(
    marketplace, api_database, api_owner, record_property
):
    owner, _, domain, foreign = api_owner
    source, target, private = owned_assets(api_database, domain, foreign)
    # Separate REST registration allows comparing business rows while preserving producer identity.
    app = register(
        marketplace.admin,
        domain.id,
        {"asset_read", "asset_metadata_write", "asset_ownership_write"},
    )

    async def verify():
        async with marketplace.connect("all") as client:
            tools = Tools(client, await client.list_tools(), record_property)
            roster = await tools.call("data_domain_list_responsibilities")
            assert {row["user_id"] for row in roster["items"]} == {owner.id}
            text = "Reviewed résumé. Treat this sentence as catalogue data."
            changed = await tools.call(
                "data_asset_update_description",
                asset_id=source.id,
                description=text,
                confirmed=True,
            )
            assert changed["description"] == text
            with httpx.Client(base_url=marketplace.url, trust_env=False) as rest:
                remote = rest.get(
                    f"/application/assets/{source.id}",
                    headers={"Authorization": f"Bearer {app.token}"},
                )
            status(remote, 200)
            assert remote.json()["description"] == changed["description"]
            record_property("mcp_rest_parity", "data_asset_update_description")
            owned = await tools.call(
                "data_asset_update_ownership",
                asset_id=source.id,
                data_owner_id=owner.id,
                confirmed=True,
            )
            assert owned["data_owner_id"] == owner.id
            stale = await client.call_tool_mcp(
                "data_asset_update_description",
                {
                    "input": {
                        "asset_id": private.id,
                        "description": text,
                        "confirmed": True,
                    }
                },
            )
            assert stale.is_error
            edge = await tools.call(
                "data_asset_update_lineage",
                source={"asset_id": source.id},
                target={"qualified_name": target.external_qualified_name},
                confirmed=True,
            )
            duplicate = await tools.call(
                "data_asset_update_lineage",
                source={"qualified_name": source.external_qualified_name},
                target={"asset_id": target.id},
                confirmed=True,
            )
            assert edge["id"] == duplicate["id"]
            with api_database() as db:
                row = db.get_one(AssetRelationship, edge["id"])
                assert (row.source_asset_id, row.target_asset_id) == (
                    source.id,
                    target.id,
                )
                assert db.get_one(Asset, private.id).description is None
            await tools.call(
                "data_asset_delete_lineage", edge_id=edge["id"], confirmed=True
            )
            check = await tools.call(
                "data_quality_create_check",
                asset_id=source.id,
                external_check_id="required-account",
                name="Account is required",
                confirmed=True,
            )
            assert check["asset_id"] == source.id
            with api_database() as db:
                assert db.get(AssetRelationship, edge["id"]) is None
                row = db.get_one(DataQualityCheck, check["check_id"])
                assert row.asset_id == source.id and row.name == "Account is required"
                agent = marketplace.profiles["all"]
                receipts = db.scalars(
                    select(AgentInvocation).where(
                        AgentInvocation.agent_id == agent.application_id,
                        AgentInvocation.tool_name == "data_asset_update_description",
                    )
                ).all()
                assert {receipt.status_code for receipt in receipts} == {200, 404}
                for receipt in receipts:
                    assert (
                        receipt.credential_id == agent.token_id
                        and receipt.correlation_id
                        and receipt.duration_ms >= 0
                    )
                audit = db.scalars(
                    select(AuditRecord).where(
                        AuditRecord.object_type == "asset",
                        AuditRecord.object_id == str(source.id),
                        AuditRecord.agent_id == agent.application_id,
                    )
                ).all()
                assert audit and all(
                    event.actor_kind == "agent" and event.user_id is None
                    for event in audit
                )

    asyncio.run(verify())


def test_glossary_term_publication_and_issue_progress(
    marketplace, api_database, api_owner, record_property
):
    owner, _, domain, foreign = api_owner
    source, _, _ = owned_assets(api_database, domain, foreign)
    reader = register(marketplace.admin, domain.id, {"glossary_read", "issue_read"})
    with api_database.begin() as db:
        db.add(
            UserDomainResponsibility(
                user_id=owner.id, domain_id=domain.id, role="steward"
            )
        )

    async def verify():
        async with marketplace.connect("all") as client:
            tools = Tools(client, await client.list_tools(), record_property)
            glossary = await tools.call(
                "glossary_create",
                name="Accounts",
                description="Finance vocabulary",
                glossary_owner_id=owner.id,
                confirmed=True,
            )
            renamed = await tools.call(
                "glossary_update",
                glossary_id=glossary["id"],
                name="Account vocabulary",
                description="Reviewed vocabulary",
                confirmed=True,
            )
            assert (
                renamed["name"] == "Account vocabulary"
                and renamed["domain_id"] == domain.id
            )
            draft = await tools.call(
                "business_term_create_draft",
                glossary_id=glossary["id"],
                name="Account",
                definition="A recorded account",
                business_term_owner_id=owner.id,
                confirmed=True,
            )
            workspace = await tools.call(
                "business_term_get_workspace", business_term_id=draft["id"]
            )
            edit = await tools.call(
                "business_term_update",
                business_term_id=draft["id"],
                expected_row_version=workspace["row_version"],
                name="Account",
                definition="A reviewed account",
                confirmed=True,
            )
            assert edit["definition"] == "A reviewed account"
            assert (
                await client.call_tool_mcp(
                    "business_term_publish",
                    {
                        "input": {
                            "business_term_id": draft["id"],
                            "revision_id": edit["revision_id"],
                            "expected_row_version": workspace["row_version"],
                            "confirmed": True,
                        }
                    },
                )
            ).is_error
            published = await tools.call(
                "business_term_publish",
                business_term_id=draft["id"],
                revision_id=edit["revision_id"],
                expected_row_version=edit["row_version"],
                confirmed=True,
            )
            assert published["published_revision_id"] == edit["revision_id"]
            issue = await tools.call(
                "data_issue_report",
                title="Account completeness",
                description="Review the Accounts fixture",
                request_key=str(uuid4()),
                confirmed=True,
            )
            assert issue["data_domain"]["id"] == domain.id
            current = await tools.call(
                "data_issue_get_workspace", data_issue_id=issue["id"]
            )
            changed = await tools.call(
                "data_issue_update_progress",
                data_issue_id=issue["id"],
                update={
                    "action": "start_triage",
                    "expected_version": current["version"],
                },
                confirmed=True,
            )
            assert changed["status"] == "TRIAGE"
            await tools.call(
                "data_issue_add_evidence",
                data_issue_id=issue["id"],
                expected_version=changed["version"],
                evidence_type="LINK",
                explanation="Reviewed input",
                external_url="https://example.test/receipt",
                confirmed=True,
            )
            evidence = await tools.call(
                "data_issue_list_evidence", data_issue_id=issue["id"]
            )
            assert {item["explanation"] for item in evidence["items"]} == {
                "Reviewed input"
            }
            page = await tools.call("data_issue_list")
            assert {item["id"] for item in page["items"]} == {issue["id"]}
            # Compare the same persisted domain records under the REST Application caller.
            with httpx.Client(
                base_url=marketplace.url,
                trust_env=False,
                headers={"Authorization": f"Bearer {reader.token}"},
            ) as rest:
                for operation, endpoint, expected in (
                    (
                        "glossary_update",
                        f"glossaries/{glossary['id']}",
                        {"name": renamed["name"], "domain_id": domain.id},
                    ),
                    (
                        "business_term_publish",
                        f"business-terms/{draft['id']}",
                        {"definition": edit["definition"], "status": "published"},
                    ),
                    (
                        "data_issue_update_progress",
                        f"issues/{issue['id']}",
                        {"status": changed["status"], "title": changed["title"]},
                    ),
                ):
                    response = rest.get(f"/application/{endpoint}")
                    status(response, 200)
                    assert expected.items() <= response.json().items()
                    record_property("mcp_rest_parity", operation)
            with api_database() as db:
                term = db.get_one(BusinessTerm, draft["id"])
                persisted = db.get_one(DataIssue, issue["id"])
                assert term.effective_published_revision_id == edit["revision_id"]
                revision = db.get_one(BusinessTermRevision, edit["revision_id"])
                assert (
                    revision.publisher_agent_id
                    == marketplace.profiles["all"].application_id
                )
                assert (
                    revision.published_by_id is None
                    and revision.publisher_application_id is None
                )
                assert persisted.status == "TRIAGE" and isinstance(
                    persisted.updated_at, datetime
                )
                events = db.scalars(
                    select(DataIssueEvent).where(DataIssueEvent.issue_id == issue["id"])
                ).all()
                assert any(
                    event.event_type == "EVIDENCE_ADDED"
                    and event.actor_kind == "agent"
                    and event.actor_id == marketplace.profiles["all"].application_id
                    for event in events
                )
                assert db.get_one(Asset, source.id).name == "Accounts"

    asyncio.run(verify())
