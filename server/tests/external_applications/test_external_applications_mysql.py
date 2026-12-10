"""Application credentials authorize only the real checked publication path on MySQL."""

from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.model import AuditRecord
from app.audit.query import list_audit_records
from app.authorization.principal import ApplicationPrincipal
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.domains.model import Domain
from app.external_agents import service as agents
from app.external_agents.model import (
    ExternalAgent,
    ExternalApplication,
)
from app.external_agents.schemas import AgentConfiguration, ExternalAgentTokenCreate
from app.external_applications import service
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
)
from app.main import app
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from tests.data_products.test_product_publications_mysql import catalog, publish
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world


def configuration(product):
    # Registry inputs contain no caller-controlled role, discriminator or MCP permissions.
    return ExternalApplicationConfiguration(
        name="Publication pipeline",
        description="Publish governed declarations",
        domain_id=product.domain_id,
        api_permissions=sorted(service.PUBLICATION_PERMISSIONS),
    )


def setup(world):
    # Every machine publisher output comes from an active Source System in its exact assigned domain.
    product, table, column, doc = catalog(world)
    source = SourceSystem(
        code=uuid4().hex,
        name=uuid4().hex,
        source_type="mysql",
        data_domain_id=product.domain_id,
        is_active=True,
    )
    world.db.add(source)
    world.db.flush()
    table.source_system_id = column.source_system_id = source.id
    from tests.publication_fixture import complete_fixture_output_inventory

    complete_fixture_output_inventory(world.db, table)
    # Machine publication selects tables only; discovered columns remain schema evidence, not memberships.
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id == column.id,
        )
    )
    elements = doc["outputPorts"][0]["customProperties"][0]["value"]["elements"]
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [
        element for element in elements if element["kind"] == "table"
    ]
    world.db.commit()
    world.db.expire_all()
    application = service.create_application(
        world.db, world.requester, configuration(product)
    )
    record, secret = service.issue_token(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationTokenCreate(
            expires_at=datetime.now(UTC) + timedelta(days=1)
        ),
    )
    return product, table, doc, application, record, secret


@pytest.fixture
def transport(world):
    # Supply only the isolated database: publication principals and human sessions are genuinely authenticated.
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def login(client, actor):
    # Administrator and owner cookies exercise the existing user resolver without overriding authorization.
    client.cookies.set(
        SESSION_COOKIE,
        create_session_token(actor.id, session_version=actor.session_version),
    )


def test_registry_type_isolation_and_shared_token_lifecycle(world, transport):
    # Cross-type IDs must fail for every management operation; rotation preserves identity and expiry.
    product, _table, _doc, application, record, secret = setup(world)
    agent_record, agent_secret = agents.create_token(
        world.db,
        world.requester,
        ExternalAgentTokenCreate(
            name="Existing agent", description="Read only", domain_id=product.domain_id
        ),
    )
    assert world.db.get(ExternalAgent, application.id) is None
    assert world.db.get(ExternalApplication, agent_record.agent_id) is None
    assert isinstance(
        service.authenticate_token(world.db, f"Bearer {secret}"), ApplicationPrincipal
    )
    for operation, credential in [
        (agents.authenticate_token, secret),
        (service.authenticate_token, agent_secret),
    ]:
        with pytest.raises(HTTPException):
            operation(world.db, f"Bearer {credential}")
    login(transport, world.requester)
    listed = transport.get("/admin/external-applications")
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    assert secret not in listed.text and record.token_hash not in listed.text
    assert [
        item["id"] for item in transport.get("/admin/external-agent-tokens").json()
    ] == [agent_record.id]
    for method, suffix, data in [
        (
            "PUT",
            "/configuration",
            AgentConfiguration(
                name="Hijack", description="Wrong type", domain_id=product.domain_id
            ).model_dump(),
        ),
        ("POST", "/rotate", None),
        ("PATCH", "", {"expires_at": None}),
        ("POST", "/expire", None),
        ("DELETE", "", None),
        ("DELETE", "/entry", None),
    ]:
        denied = transport.request(
            method, f"/admin/external-agent-tokens/{record.id}{suffix}", json=data
        )
        assert denied.status_code == 404, denied.text
    assert (
        transport.get(
            f"/admin/external-applications/{agent_record.agent_id}"
        ).status_code
        == 404
    )
    assert (
        transport.delete(
            f"/admin/external-applications/{application.id}/tokens/{agent_record.id}"
        ).status_code
        == 404
    )
    rotated = transport.post(
        f"/admin/external-applications/{application.id}/tokens/{record.id}/rotate"
    )
    assert rotated.status_code == 201, rotated.text
    replacement = rotated.json()
    assert replacement["id"] != record.id and replacement["token"] != secret
    with pytest.raises(HTTPException):
        service.authenticate_token(world.db, f"Bearer {secret}")
    assert (
        service.authenticate_token(
            world.db, f"Bearer {replacement['token']}"
        ).application_id
        == application.id
    )
    assert (
        transport.patch(
            f"/admin/external-applications/{application.id}/tokens/{replacement['id']}",
            json={"expires_at": (datetime.now(UTC) + timedelta(days=2)).isoformat()},
        ).status_code
        == 200
    )
    assert (
        transport.post(
            f"/admin/external-applications/{application.id}/tokens/{replacement['id']}/expire"
        ).status_code
        == 200
    )
    with pytest.raises(HTTPException):
        service.authenticate_token(world.db, f"Bearer {replacement['token']}")
    assert (
        transport.patch(
            f"/admin/external-applications/{application.id}/tokens/{replacement['id']}",
            json={"expires_at": None},
        ).status_code
        == 409
    )


def test_registration_validation_authority_and_immutable_kind(world, transport):
    # Accountable domains are mandatory and application access cannot become an agent grant.
    product, _table, _doc, application, _record, _secret = setup(world)
    login(transport, world.requester)
    data = configuration(product).model_dump(exclude_unset=True)
    for changes in [
        {"domain_id": None},
        {"domain_id": 999999},
        {"permissions": ["data_management_search"]},
        {"client_type": "external_agent"},
        {"domain_role": "lead_data_steward"},
    ]:
        assert (
            transport.post(
                "/admin/external-applications", json=data | changes
            ).status_code
            == 422
        )
    assert (
        transport.post(
            "/admin/external-applications",
            json={key: value for key, value in data.items() if key != "domain_id"},
        ).status_code
        == 422
    )
    login(transport, world.owner)
    assert transport.get("/admin/external-applications").status_code == 403
    assert transport.post("/admin/external-applications", json=data).status_code == 403
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.connection().execute(
            text("UPDATE external_agent SET client_type='external_agent' WHERE id=:id"),
            {"id": application.id},
        )


@pytest.mark.parametrize(
    "state",
    [
        "disabled",
        "revoked",
        "expired",
        "deleted",
        "domain_deleted",
        "missing_capability",
    ],
)
def test_inactive_application_cannot_authenticate(world, transport, state):
    # Each request resolves live identity and credential state, never a cached role from the issuer.
    product, _table, doc, application, record, secret = setup(world)
    if state == "disabled":
        application.enabled = False
    elif state == "revoked":
        record.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    elif state == "expired":
        record.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            seconds=1
        )
    elif state == "domain_deleted":
        application.domain_id = None
    elif state == "missing_capability":
        application.permissions = []
    else:
        service.delete_application(world.db, world.requester, application.id)
    world.db.commit()
    response = transport.post(
        "/data-product-publications/validate",
        headers={"Authorization": f"Bearer {secret}"},
        json={"declaration": doc, "data_product_id": product.id},
    )
    assert response.status_code == (403 if state == "missing_capability" else 401)
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == product.id)
        )
        == 0
    )


def test_real_bearer_publication_retry_yaml_and_application_audit(world, transport):
    # Publication, immutable receipts and audit all identify the application, never the administrator or an agent.
    product, _table, doc, application, _record, secret = setup(world)
    headers = {"Authorization": f"Bearer {secret}"}
    original = "# Original application declaration\n" + yaml.safe_dump(
        doc, sort_keys=False
    )
    data = {"declaration": original, "data_product_id": product.id, "confirmed": True}
    assert (
        transport.post(
            "/data-product-publications/validate",
            headers=headers,
            json={key: value for key, value in data.items() if key != "confirmed"},
        ).status_code
        == 200
    )
    created = transport.post("/data-product-publications", headers=headers, json=data)
    assert created.status_code == 201, created.text
    release = created.json()
    assert release["actor_application_id"] == application.id
    assert release["actor_user_id"] is None and release["actor_agent_id"] is None
    assert release["actor_snapshot"]["kind"] == "external_application"
    assert (
        transport.post("/data-product-publications", headers=headers, json=data).json()[
            "id"
        ]
        == release["id"]
    )
    for path in [
        f"/data-products/{product.id}/releases",
        f"/data-products/{product.id}/releases/1.0.0",
        f"/data-products/{product.id}/releases/1.0.0/yaml",
    ]:
        response = transport.get(path, headers=headers)
        assert response.status_code == 200, response.text
    viewed = response.json()
    assert (
        viewed["yaml_text"] == original
        and viewed["release"]["publisher"]["kind"] == "external_application"
    )
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(AuditRecord.application_id == application.id)
        )
    )
    assert receipts and all(
        row.actor_kind == "application" and row.agent_id is None and row.user_id is None
        for row in receipts
    )
    history = list_audit_records(
        world.db,
        world.requester,
        actor_kind="application",
        actor_search=application.name,
    )
    assert history.total and history.items[0].application_name == application.name
    service.delete_application(world.db, world.requester, application.id)
    login(transport, world.requester)
    assert (
        transport.get(f"/data-products/{product.id}/releases/1.0.0/yaml").json()[
            "release"
        ]["publisher"]["kind"]
        == "external_application"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/domains",
        "/auth/session",
        "/admin/external-agent-tokens",
        "/admin/external-applications",
        "/data-products",
        "/data-products/1/publication-detail",
        "/data-products/1/releases/1.0.0/drift",
    ],
)
def test_application_cannot_fall_back_to_admin_cookie(world, transport, path):
    # An explicit application credential takes precedence even when a human browser session is present.
    _product, _table, _doc, _application, _record, secret = setup(world)
    login(transport, world.requester)
    assert transport.get(
        path, headers={"Authorization": f"Bearer {secret}"}
    ).status_code in (401, 403)


def test_mcp_discovery_uses_agent_only_authentication(world, monkeypatch):
    # Execute the actual MCP grant resolver with the isolated database, without mocking principal authorization.
    from app.mcp import service as mcp_service

    _product, _table, _doc, _application, _record, secret = setup(world)
    monkeypatch.setattr(mcp_service, "SessionLocal", lambda: nullcontext(world.db))
    with pytest.raises(HTTPException) as rejected:
        mcp_service.agent_tool_grants(f"Bearer {secret}")
    assert rejected.value.status_code == 401


@pytest.mark.parametrize("reference", ["root_domain", "target", "predecessor", "asset"])
def test_cross_domain_publication_rolls_back(world, transport, reference):
    # Body claims, predecessor IDs and Qualified Names cannot widen the authenticated assigned domain.
    product, table, doc, application, _record, secret = setup(world)
    other = Domain(
        name=uuid4().hex,
        description="Other domain",
        functional_owner_id=world.requester.id,
    )
    world.db.add(other)
    world.db.commit()
    data = {
        "declaration": deepcopy(doc),
        "data_product_id": product.id,
        "confirmed": True,
    }
    if reference == "root_domain":
        data["declaration"]["domain"] = other.name
        data["declaration"]["customProperties"][0]["value"]["domain_id"] = other.id
    elif reference == "target":
        application.domain_id = other.id
    elif reference == "predecessor":
        publish(world, product, doc)
        application.domain_id = other.id
        data.pop("data_product_id")
        data["predecessor_id"] = product.id
        data["declaration"]["version"] = "2.0.0"
        data["declaration"]["domain"] = other.name
        data["declaration"]["customProperties"][0]["value"]["domain_id"] = other.id
    else:
        assert table.source_system is not None
        # Reassignment must refresh inherited output domains before the application retries publication.
        update_source_system(
            table.source_system.id,
            SourceSystemUpdate(data_domain_id=other.id),
            world.db,
            world.requester,
        )
    world.db.commit()
    before = world.db.scalar(select(func.count()).select_from(DataProductRelease))
    response = transport.post(
        "/data-product-publications",
        headers={"Authorization": f"Bearer {secret}"},
        json=data,
    )
    assert response.status_code in (403, 404, 409, 422), response.text
    assert (
        world.db.scalar(select(func.count()).select_from(DataProductRelease)) == before
    )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProduct)
            .where(DataProduct.predecessor_id == product.id)
        )
        == 0
    )


def test_application_draft_needs_human_acknowledgement(world, transport):
    # Machine nomination creates an ordinary owner task; only that human can enable publication.
    product, _table, doc, _application, _record, secret = setup(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.commit()
    doc["id"] = str(uuid4())
    headers = {"Authorization": f"Bearer {secret}"}
    created = transport.post(
        "/data-product-publication-drafts",
        headers=headers,
        json={"declaration": doc, "confirmed": True},
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert (
        draft["publication_method"] == "programmatic"
        and not draft["ownership_acknowledged"]
    )
    data = {"declaration": doc, "data_product_id": draft["id"], "confirmed": True}
    assert (
        transport.post(
            "/data-product-publications", headers=headers, json=data
        ).status_code
        == 422
    )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == draft["id"])
        )
        == 0
    )
    assert (
        transport.post(
            f"/data-products/{draft['id']}/acknowledge-ownership",
            headers=headers,
            json={"motivation": "Machine"},
        ).status_code
        == 401
    )
    login(transport, world.owner)
    assert (
        transport.post(
            f"/data-products/{draft['id']}/acknowledge-ownership",
            json={"motivation": "I accept responsibility for this new product."},
        ).status_code
        == 200
    )
    result = transport.post("/data-product-publications", headers=headers, json=data)
    assert result.status_code == 201, result.text


def test_application_version_rules_and_validation_rollback(world, transport):
    # Application revisions and successors use the existing semantic-version rules and immutable release history.
    product, _table, doc, application, _record, secret = setup(world)
    headers = {"Authorization": f"Bearer {secret}"}
    broken = deepcopy(doc)
    broken.pop("kind")
    failed = transport.post(
        "/data-product-publications",
        headers=headers,
        json={"declaration": broken, "data_product_id": product.id, "confirmed": True},
    )
    assert failed.status_code == 422
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == product.id)
        )
        == 0
    )
    first = transport.post(
        "/data-product-publications",
        headers=headers,
        json={"declaration": doc, "data_product_id": product.id, "confirmed": True},
    )
    assert first.status_code == 201, first.text
    original = first.json()["declaration"]
    patch = deepcopy(doc)
    patch["version"] = "1.0.1"
    patch["description"]["purpose"] = "A clarified purpose"
    revised = transport.post(
        "/data-product-publications",
        headers=headers,
        json={
            "declaration": patch,
            "data_product_id": product.id,
            "expected_current_version": "1.0.0",
            "confirmed": True,
        },
    )
    assert revised.status_code == 201, revised.text
    assert revised.json()["actor_application_id"] == application.id
    assert (
        transport.get(
            f"/data-products/{product.id}/releases/1.0.0", headers=headers
        ).json()["declaration"]
        == original
    )
    successor = deepcopy(doc)
    successor["version"] = "2.0.0"
    created = transport.post(
        "/data-product-publications",
        headers=headers,
        json={
            "declaration": successor,
            "family_id": product.family_id,
            "predecessor_id": product.id,
            "confirmed": True,
        },
    )
    assert created.status_code == 409, created.text
    assert created.json()["detail"]["code"] == "OWNER_ACKNOWLEDGEMENT"
