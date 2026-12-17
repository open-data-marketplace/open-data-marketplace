"""MCP maintenance follows API Asset policy without altering existing Product-membership reads."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetType
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.core.database.session import engine
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation, ExternalAgent, ExternalAgentToken
from app.external_agents.permissions import API_POLICY_TOOLS, ASSET_WRITE_TOOLS
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, dispatch, negotiate
from tests.mcp.test_search_pool_postgresql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)


@pytest.fixture
def maintenance(world, mounted_client):
    # Unlinked Assets expose accidental reuse of the old Product-membership read scope.
    with world.sessions.begin() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        agent = db.get_one(ExternalAgent, world.agent_id)
        domain = db.get_one(Domain, agent.domain_id)
        other = User(
            username="maintenance-owner",
            password="unused",
            email="PRIVATE@example.test",
            display_name="Finance steward",
        )
        db.add(other)
        foreign = Domain(
            name="Foreign", description="Private domain", functional_owner_id=human.id
        )
        db.add(foreign)
        db.flush()
        db.add_all(
            [
                UserDomainResponsibility(
                    user_id=other.id, domain_id=domain.id, role=role
                )
                for role in ("steward", "lead_data_steward")
            ]
        )
        sources = [
            SourceSystem(
                code=f"maintenance-{i}",
                name=f"Maintenance source {i}",
                source_type="mysql",
                data_domain_id=scope,
                is_active=True,
            )
            for i, scope in enumerate((domain.id, foreign.id))
        ]
        db.add_all(sources)
        db.flush()
        kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        assert kind is not None
        assets = [
            Asset(
                name=name,
                asset_type_id=kind,
                source_system_id=source,
                description="Before",
                scan_eligible=eligible,
            )
            for name, source, eligible in [
                ("Unlinked Finance table", sources[0].id, True),
                ("Foreign table", sources[1].id, True),
                ("Excluded table", sources[0].id, False),
                ("Unassigned owned table", None, True),
            ]
        ]
        db.add_all(assets)
        db.flush()
        assets[-1].data_owner_id = human.id
        assets[-1].data_owner_since = datetime.now(UTC).replace(tzinfo=None)
        agent.permissions = ["data_asset_get", "data_asset_search", *API_POLICY_TOOLS]
        values = SimpleNamespace(
            asset=assets[0].id,
            foreign=assets[1].id,
            excluded=assets[2].id,
            unassigned=assets[3].id,
            owner=other.id,
            domain=domain.id,
        )
    # Persist a retained exclusion after normal assignment initialization has resolved the new Assets.
    with world.sessions.begin() as db:
        set_audit_actor(db, db.get_one(User, world.human_id))
        db.execute(
            update(Asset).where(Asset.id == values.excluded).values(scan_eligible=False)
        )
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    return values


def invoke(client, name, **values):
    # Keep a complete wire response; no caller identity, role or domain can be smuggled into input.
    return dispatch(client, name, {"input": values})


def problem(response):
    # Available-tool resource failures retain the established safe execution-error contract.
    assert response["result"]["isError"] is True
    return json.loads(response["result"]["content"][0]["text"])


def test_exact_domain_roster_and_atomic_metadata_workflow(
    world, mounted_client, maintenance
):
    # A Reader with deliberately selected write grants uses API policy, not inherited human stewardship.
    row = maintenance
    # Existing search remains Product-membership scoped, while explicitly granted direct reads remain global.
    assert (
        invoke(
            mounted_client, "data_asset_search", asset_name="Unlinked Finance table"
        )["result"]["structuredContent"]["items"]
        == []
    )
    assert not invoke(mounted_client, "data_asset_get", asset_id=row.foreign)[
        "result"
    ].get("isError")
    roster = invoke(mounted_client, "data_domain_list_responsibilities")["result"][
        "structuredContent"
    ]
    assert roster["domain_id"] == row.domain and roster["total"] == 2
    person = next(item for item in roster["items"] if item["user_id"] == row.owner)
    assert (
        person["roles"] == ["lead_data_steward", "steward"]
        and person["display_name"] == "Finance steward"
    )
    assert set(person) == {
        "user_id",
        "display_name",
        "roles",
    } and "PRIVATE" not in json.dumps(roster)
    filtered = invoke(
        mounted_client,
        "data_domain_list_responsibilities",
        role="steward",
        search="FINANCE",
        limit=1,
    )["result"]["structuredContent"]
    assert filtered["total"] == 1 and filtered["items"] == [person]
    description = invoke(
        mounted_client,
        "data_asset_update_description",
        asset_id=row.asset,
        description="Reviewed",
        confirmed=True,
    )["result"]["structuredContent"]
    assert (
        description["description"] == "Reviewed"
        and description["data_owner_id"] is None
    )
    assigned = invoke(
        mounted_client,
        "data_asset_update_ownership",
        asset_id=row.asset,
        data_owner_id=row.owner,
        confirmed=True,
    )["result"]["structuredContent"]
    assert assigned["data_owner_id"] == row.owner and assigned["data_owner_since"]
    repeated = invoke(
        mounted_client,
        "data_asset_update_ownership",
        asset_id=row.asset,
        data_owner_id=row.owner,
        confirmed=True,
    )["result"]["structuredContent"]
    assert repeated["data_owner_since"] == assigned["data_owner_since"]
    cleared = invoke(
        mounted_client,
        "data_asset_update_ownership",
        asset_id=row.asset,
        data_owner_id=None,
        confirmed=True,
    )["result"]["structuredContent"]
    assert cleared["data_owner_id"] is None and cleared["data_owner_since"] is None
    with world.sessions() as db:
        history = list(
            db.scalars(
                select(AssetHistory)
                .where(AssetHistory.asset_id == row.asset)
                .order_by(AssetHistory.id)
            )
        )
        assert len(history) == 3
        assert all(
            item.actor_kind == "agent"
            and item.agent_id == world.agent_id
            and item.user_id is None
            for item in history
        )
        receipts = list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name.in_(ASSET_WRITE_TOOLS)
                )
            )
        )
        assert len(receipts) == 4 and all(
            item.status_code == 200 and item.agent_id == world.agent_id
            for item in receipts
        )
        audit = list(
            db.scalars(
                select(AuditRecord).where(
                    AuditRecord.object_type == "asset",
                    AuditRecord.object_id == str(row.asset),
                )
            )
        )
        assert any(
            item.actor_kind == "agent" and item.agent_id == world.agent_id
            for item in audit
        )


@pytest.mark.parametrize("which", ["foreign", "excluded", "unassigned"])
def test_api_domain_and_eligibility_cannot_be_bypassed_by_global_reads(
    world, mounted_client, maintenance, which
):
    # An owner in the agent's domain never substitutes for the Asset's exact effective domain.
    identity = getattr(maintenance, which)
    if which != "excluded":
        assert not invoke(mounted_client, "data_asset_get", asset_id=identity)[
            "result"
        ].get("isError")
    for name, payload in [
        ("data_asset_update_description", {"description": "Forbidden"}),
        ("data_asset_update_ownership", {"data_owner_id": maintenance.owner}),
    ]:
        assert (
            problem(
                invoke(
                    mounted_client, name, asset_id=identity, confirmed=True, **payload
                )
            )["code"]
            == "not_found_or_forbidden"
        )
    with world.sessions() as db:
        asset = db.get_one(
            Asset, identity, execution_options={"include_excluded_assets": True}
        )
        assert asset.description == "Before"


def test_new_grants_default_denied_and_prerequisite_does_not_auto_grant(
    world, mounted_client, maintenance
):
    # An old registration keeps its original read grants and gains no maintenance authority.
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = ["data_asset_get"]
    for name in API_POLICY_TOOLS:
        response = invoke(mounted_client, name)
        assert response["error"]["code"] == -32602
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            "data_asset_update_description"
        ]
    denied = invoke(
        mounted_client,
        "data_asset_update_description",
        asset_id=maintenance.asset,
        description="No read grant",
        confirmed=True,
    )
    assert problem(denied)["code"] == "not_found_or_forbidden"
    with world.sessions() as db:
        assert db.get_one(ExternalAgent, world.agent_id).permissions == [
            "data_asset_update_description"
        ]


@pytest.mark.parametrize(
    "payload",
    [
        {"asset_id": 1, "description": "x"},
        {"asset_id": 1, "description": "x", "confirmed": False},
        {"asset_id": 1, "description": "x", "confirmed": True, "data_owner_id": 1},
        {"asset_id": 1, "description": "x", "confirmed": True, "domain_id": 1},
    ],
)
def test_field_isolation_and_explicit_confirmation(
    mounted_client, maintenance, payload
):
    # Description authority never changes ownership or accepts caller-supplied scope.
    assert (
        problem(invoke(mounted_client, "data_asset_update_description", **payload))[
            "code"
        ]
        == "invalid_input"
    )


def test_invalid_owner_contributions_and_live_credential(
    world, mounted_client, maintenance
):
    # Rejections leave existing metadata intact and a revoked credential cannot reuse its transport session.
    assert (
        problem(
            invoke(
                mounted_client,
                "data_asset_update_ownership",
                asset_id=maintenance.asset,
                data_owner_id=2**31 - 1,
                confirmed=True,
            )
        )["code"]
        == "not_found_or_forbidden"
    )
    with world.sessions.begin() as db:
        db.add(
            DomainFeatureScope(
                domain_id=maintenance.domain, catalogue_foundation_enabled=False
            )
        )
    response = invoke(
        mounted_client,
        "data_asset_update_description",
        asset_id=maintenance.asset,
        description="Paused",
        confirmed=True,
    )
    assert problem(response)["code"] == "domain_contribution_disabled"
    with world.sessions.begin() as db:
        db.get_one(ExternalAgentToken, world.token_id).revoked_at = datetime.now(
            UTC
        ).replace(tzinfo=None)
    assert (
        problem(
            invoke(
                mounted_client,
                "data_asset_update_description",
                asset_id=maintenance.asset,
                description="Revoked",
                confirmed=True,
            )
        )["code"]
        == "authentication_required"
    )


def test_commit_failure_rolls_back_asset_history_and_success_receipt(
    world, mounted_client, maintenance
):
    # A failed Asset commit must never leave a successful mutation receipt or partial semantic history.
    def fail_commit(db):
        # Simulate storage failure at the final commit boundary, after history has been staged.
        if any(
            isinstance(item, Asset) and item.description == "Fail commit"
            for item in db.identity_map.values()
        ):
            raise IntegrityError("controlled failure", {}, RuntimeError("PRIVATE"))

    event.listen(Session, "before_commit", fail_commit)
    try:
        response = invoke(
            mounted_client,
            "data_asset_update_description",
            asset_id=maintenance.asset,
            description="Fail commit",
            confirmed=True,
        )
        assert problem(response)["code"] == "changed"
    finally:
        event.remove(Session, "before_commit", fail_commit)
    with world.sessions() as db:
        assert db.get_one(Asset, maintenance.asset).description == "Before"
        assert (
            db.scalar(
                select(func.count())
                .select_from(AssetHistory)
                .where(AssetHistory.asset_id == maintenance.asset)
            )
            == 0
        )
        assert not list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name == "data_asset_update_description",
                    AgentInvocation.status_code == 200,
                )
            )
        )


@pytest.mark.parametrize(
    "name,payload",
    [
        ("data_asset_update_description", {"description": "Reviewed"}),
        ("data_asset_update_ownership", {"data_owner_id": None}),
    ],
)
def test_description_and_ownership_grants_are_independent(
    world, mounted_client, maintenance, name, payload
):
    # The other field and responsibility lookup remain unavailable even when one mutation is explicitly authorized.
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = ["data_asset_get", name]
    result = invoke(
        mounted_client, name, asset_id=maintenance.asset, confirmed=True, **payload
    )
    assert not result["result"].get("isError")
    for denied in set(API_POLICY_TOOLS) - {name}:
        assert invoke(mounted_client, denied)["error"]["code"] == -32602


@pytest.mark.parametrize(
    "change,status",
    [("grant", 403), ("domain", 401), ("enabled", 401), ("expired", 401)],
)
def test_shared_write_rechecks_stale_agent_snapshot(world, maintenance, change, status):
    # Direct service callers cannot use a principal resolved before an administrator changed authority.
    from fastapi import HTTPException

    from app.assets.schemas import AssetBusinessMetadataUpdate
    from app.external_agents.service import authenticate_token
    from app.external_applications.asset_service import update_business_metadata

    with world.sessions() as db:
        actor = authenticate_token(db, world.request("agent").headers["authorization"])
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        if change == "grant":
            agent.permissions = ["data_asset_get"]
        elif change == "domain":
            agent.domain_id = None
        elif change == "enabled":
            agent.enabled = False
        else:
            db.get_one(ExternalAgentToken, world.token_id).expires_at = datetime.now(
                UTC
            ).replace(tzinfo=None)
    with world.sessions() as db:
        with pytest.raises(HTTPException) as error:
            update_business_metadata(
                maintenance.asset,
                AssetBusinessMetadataUpdate(description="Stale"),
                db,
                actor,
            )
        assert error.value.status_code == status
        db.rollback()
        assert db.get_one(Asset, maintenance.asset).description == "Before"


def test_human_mcp_session_cannot_use_integration_write_policy(
    world, mounted_client, maintenance
):
    # Human administrators retain their existing human Asset APIs rather than acquiring agent-only integration tools.
    from app.core.dependencies import SESSION_COOKIE
    from app.core.security import create_session_token

    with world.sessions.begin() as db:
        db.get_one(User, world.human_id).role = "admin"
    mounted_client.headers.pop("Authorization")
    mounted_client.headers["Origin"] = ORIGIN
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    assert (
        problem(invoke(mounted_client, "data_domain_list_responsibilities"))["code"]
        == "not_found_or_forbidden"
    )
    assert (
        problem(
            invoke(
                mounted_client,
                "data_asset_update_description",
                asset_id=maintenance.asset,
                description="No bypass",
                confirmed=True,
            )
        )["code"]
        == "not_found_or_forbidden"
    )
    with world.sessions() as db:
        assert db.get_one(Asset, maintenance.asset).description == "Before"


def test_catalogue_and_reference_describe_new_default_denied_authority():
    # The backend registry, registration catalogue and generated reference agree without changing stored grants.
    import asyncio

    from app.external_agents.access_policy import access_facts
    from app.external_agents.catalogue import reference
    from app.external_agents.schemas import AgentConfiguration
    from app.mcp.tools import mcp

    registry = asyncio.run(mcp.get_tools())
    document = reference(registry)
    for name in API_POLICY_TOOLS:
        tool = next(row for row in document.tools if row.name == name)
        assert tool.supported_callers == ["external_agent"]
        assert tool.permissions[0].available
        if name in ASSET_WRITE_TOOLS:
            assert access_facts(name)["required_permissions"] == [
                name,
                "data_asset_get",
            ]
            assert tool.annotations["readOnlyHint"] is False
            assert (
                registry[name].parameters["properties"]["input"]["properties"][
                    "confirmed"
                ]["const"]
                is True
            )
    for role in ("reader", "steward", "lead_data_steward"):
        assert (
            AgentConfiguration(
                name="Agent", description="Review", domain_id=1, domain_role=role
            ).permissions
            == []
        )
