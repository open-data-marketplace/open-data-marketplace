"""Integration tests for Check registration and the receipt's ownership boundary."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.history_service import finalize_history_unit, stage_existing
from app.assets.model import Asset, AssetType
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.authorization.principal import AgentPrincipal
from app.data_quality import service as quality
from app.data_quality.model import DataQualityCheck
from app.data_quality.schemas import (
    DataQualityCheckCreate,
    DataQualityCheckUpdate,
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent
from app.external_agents.permissions import QUALITY_CHECK_CREATE
from app.external_agents.service import issue_credential
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.mcp.test_glossary_authoring import invoke, problem
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, negotiate
from tests.mcp.test_search_pool_postgresql import world as world

HISTORY = "data_quality_get_check_history"


@pytest.fixture
def checks(world, mounted_client):
    # Source defaults own the first unlinked Asset; the second has an explicit foreign domain.
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = [HISTORY]
        foreign = Domain(
            name="Other Quality Domain",
            description="",
            functional_owner_id=world.human_id,
        )
        source = SourceSystem(
            code="quality-receipt",
            name="Quality Source",
            source_type="mysql",
            data_domain_id=agent.domain_id,
        )
        db.add_all([foreign, source])
        db.flush()
        kind = db.scalars(select(AssetType.id).where(AssetType.code == "table")).one()
        own = Asset(
            name="Accounts",
            asset_type_id=kind,
            origin="manual",
            source_system_id=source.id,
        )
        other = Asset(
            name="Foreign accounts",
            asset_type_id=kind,
            origin="manual",
            source_system_id=source.id,
            data_domain_id=foreign.id,
        )
        db.add_all([own, other])
        db.flush()
        ids = SimpleNamespace(
            asset=own.id, foreign_asset=other.id, foreign_domain=foreign.id
        )
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    return ids


def register(client, asset_id, **changes):
    # Stable external identity represents one reviewed definition on the Asset.
    values = dict(
        asset_id=asset_id,
        external_check_id="account-present",
        name="Account ID is present",
        confirmed=True,
    )
    return invoke(client, QUALITY_CHECK_CREATE, **(values | changes))


def test_registration_and_history_recheck_grants_and_current_asset_domain(
    world, mounted_client, checks
):
    # A read grant alone leaves creation unavailable, and a create grant alone grants no history.
    assert register(mounted_client, checks.asset)["error"]["code"] == -32602
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [QUALITY_CHECK_CREATE]
    assert (
        problem(register(mounted_client, checks.foreign_asset))["code"]
        == "not_found_or_forbidden"
    )
    assert (
        problem(register(mounted_client, checks.asset, confirmed=False))["code"]
        == "invalid_input"
    )
    assert (
        problem(register(mounted_client, checks.asset, provider="soda"))["code"]
        == "invalid_input"
    )
    receipt = register(mounted_client, checks.asset)["result"]["structuredContent"]
    assert receipt["created"] is True and receipt["asset_id"] == checks.asset
    identity = receipt["check_id"]
    assert (
        invoke(mounted_client, HISTORY, data_quality_check_id=identity)["error"]["code"]
        == -32602
    )
    replay = register(mounted_client, checks.asset)["result"]["structuredContent"]
    assert replay == {"check_id": identity, "asset_id": checks.asset, "created": False}
    assert (
        problem(register(mounted_client, checks.asset, name="Changed"))["code"]
        == "changed"
    )
    with world.sessions.begin() as db:
        stored = db.get_one(DataQualityCheck, identity)
        assert stored.name == "Account ID is present"
        assert stored.provider == "external_agent"
        assert stored.external_instance == f"external-agent:{world.agent_id}"
        assert (
            db.scalar(
                select(AuditRecord.agent_id).where(
                    AuditRecord.object_type == "data_quality_check",
                    AuditRecord.object_id == str(identity),
                )
            )
            == world.agent_id
        )
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            QUALITY_CHECK_CREATE,
            HISTORY,
        ]
    # The receipt reaches its own Check even when no Data Product links to the target Asset.
    history = invoke(mounted_client, HISTORY, data_quality_check_id=identity)["result"][
        "structuredContent"
    ]
    assert history["check"]["id"] == identity and history["items"] == []
    with world.sessions.begin() as db:
        asset = db.get_one(Asset, checks.asset)
        set_audit_actor(db, db.get_one(User, world.human_id))
        stage_existing(db, asset)
        asset.data_domain_id = checks.foreign_domain
        finalize_history_unit(db)
    assert (
        problem(invoke(mounted_client, HISTORY, data_quality_check_id=identity))["code"]
        == "not_found_or_forbidden"
    )
    assert (
        problem(register(mounted_client, checks.asset))["code"]
        == "not_found_or_forbidden"
    )


def test_each_agent_owns_its_check_even_with_shared_asset_and_external_id(
    world, mounted_client, checks
):
    # A second agent can create its own definition but cannot recover or ingest against the first agent's Check.
    with world.sessions.begin() as db:
        first = db.get_one(ExternalAgent, world.agent_id)
        first.permissions = [QUALITY_CHECK_CREATE]
        second = ExternalAgent(
            name="Second Quality agent",
            description="",
            domain_id=first.domain_id,
            domain_role="reader",
            enabled=True,
            created_by_id=world.human_id,
            permissions=[QUALITY_CHECK_CREATE, HISTORY, "data_quality.ingest"],
        )
        db.add(second)
        db.flush()
        credential, secret = issue_credential(
            db, db.get_one(User, world.human_id), second, None
        )
        assert second.domain_id is not None
        second_principal = AgentPrincipal(
            second.id,
            credential.id,
            second.name,
            second.domain_id,
            "reader",
            frozenset(second.permissions),
        )
    identity = register(mounted_client, checks.asset)["result"]["structuredContent"][
        "check_id"
    ]
    mounted_client.headers["Authorization"] = f"Bearer {secret}"
    negotiate(mounted_client, PROTOCOLS[-1])
    assert (
        problem(invoke(mounted_client, HISTORY, data_quality_check_id=identity))["code"]
        == "not_found_or_forbidden"
    )
    own = register(mounted_client, checks.asset)["result"]["structuredContent"]
    assert own["created"] and own["check_id"] != identity
    assert (
        invoke(mounted_client, HISTORY, data_quality_check_id=own["check_id"])[
            "result"
        ]["structuredContent"]["check"]["id"]
        == own["check_id"]
    )
    with world.sessions() as db, pytest.raises(HTTPException) as error:
        quality.create_execution(
            db,
            second_principal,
            DataQualityExecutionCreate(
                started_at=datetime.now(UTC),
                results=[DataQualityResultInput(check_id=identity, outcome="pass")],
            ),
        )
    assert error.value.status_code == 403


def test_check_management_preserves_agent_provenance(world, mounted_client, checks):
    # Ordinary management can maintain severity and status while producer assignment stays server-owned.
    with world.sessions.begin() as db:
        admin = User(
            username="quality-admin",
            password="unused",
            email="quality-admin@example.test",
            role="admin",
        )
        db.add(admin)
        db.get_one(ExternalAgent, world.agent_id).permissions = [QUALITY_CHECK_CREATE]
        db.flush()
        admin_id = admin.id
    identity = register(mounted_client, checks.asset)["result"]["structuredContent"][
        "check_id"
    ]
    with world.sessions() as db:
        admin = db.get_one(User, admin_id)
        set_audit_actor(db, admin)
        with pytest.raises(HTTPException, match="reserved for agent registration"):
            quality.create_check(
                db,
                admin,
                DataQualityCheckCreate(
                    asset_id=checks.asset,
                    name="Spoofed producer",
                    provider="external_agent",
                    external_instance=f"external-agent:{world.agent_id}",
                ),
            )
        with pytest.raises(HTTPException, match="producer identity is fixed"):
            quality.update_check(
                db,
                admin,
                identity,
                DataQualityCheckUpdate(external_check_id="different"),
            )
        governed = quality.update_check(
            db, admin, identity, DataQualityCheckUpdate(status="inactive")
        )
        assert (
            governed.status == "inactive"
            and governed.external_check_id == "account-present"
        )
