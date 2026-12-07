"""Exercise Data Custodian writes through canonical, live Application Domain scope."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset, AssetAttributeType, AssetRelationshipType, AssetType
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@dataclass
class World:
    db: Session
    client: TestClient
    actor: User
    admin: User
    domains: list[ApplicationDomain]
    sources: list[SourceSystem]
    assets: list[Asset]
    asset_type: AssetType
    responsibility_role: str


@pytest.fixture(params=["data_custodian", "data_engineer"])
def world(request: pytest.FixtureRequest) -> Generator[World, None, None]:
    # Savepoints isolate custody fixtures without resetting the catalogue between requests.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        admin = User(username=uuid4().hex, password="unused", email="", role="admin")
        custodian = User(
            username=uuid4().hex, password="unused", email="", role="guest"
        )
        db.add_all([admin, custodian])
        db.flush()
        domains = []
        # Persist a deeper branch than today's UI supports to prove authorization has no depth cap.
        for index in range(7):
            domain = ApplicationDomain(
                name=f"Custody {index}",
                description="Applications",
                application_domain_owner_id=admin.id,
                parent_application_domain_id=domains[-1].id
                if index and index < 6
                else None,
            )
            db.add(domain)
            db.flush()
            domains.append(domain)
        sibling = ApplicationDomain(
            name="Sibling",
            description="Outside custody",
            application_domain_owner_id=admin.id,
            parent_application_domain_id=domains[0].id,
        )
        db.add(sibling)
        db.flush()
        domains.append(sibling)
        db.add(
            UserApplicationDomainResponsibility(
                user_id=custodian.id,
                application_domain_id=domains[1].id,
                role=request.param,
            )
        )
        sources = [
            SourceSystem(
                code=uuid4().hex,
                name=uuid4().hex,
                source_type="mysql",
                application_domain_id=domain.id,
            )
            for domain in domains
        ]
        sources.append(
            SourceSystem(code=uuid4().hex, name=uuid4().hex, source_type="mysql")
        )
        asset_type = AssetType(code=uuid4().hex, name="Custody table", is_active=True)
        db.add_all([*sources, asset_type])
        db.flush()
        assets = [
            Asset(
                asset_type_id=asset_type.id,
                name=f"Asset {index}",
                source_system_id=source.id,
                origin="manual",
                status="active",
            )
            for index, source in enumerate(sources)
        ]
        db.add_all(assets)
        db.commit()
        state = World(
            db,
            TestClient(app),
            custodian,
            admin,
            domains,
            sources,
            assets,
            asset_type,
            request.param,
        )
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: state.actor
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def capability(world: World, asset_id: int) -> dict:
    # Browser controls consume the same policy as the actual write endpoints.
    response = world.client.get(
        "/authorization/capabilities",
        params={"resource_type": "data_asset", "resource_id": asset_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("index", range(9))
def test_direct_deep_inheritance_and_parent_sibling_null_isolation(
    world: World, index: int
) -> None:
    # Custody flows from domain 1 to all descendants, never to its parent, sibling or null sources.
    allowed = 1 <= index <= 5
    asset = world.assets[index]
    for key in ("edit", "delete", "manage_ownership", "manage_relationships"):
        assert capability(world, asset.id)[key] is allowed
    expected = 200 if allowed else 403
    assert (
        world.client.patch(
            f"/assets/{asset.id}", json={"description": "Maintained"}
        ).status_code
        == expected
    )
    assert (
        world.client.patch(
            f"/data-assets/{asset.id}", json={"description": "Business definition"}
        ).status_code
        == expected
    )
    assert world.client.delete(f"/assets/{asset.id}").status_code == expected
    response = world.client.post(
        "/assets",
        json={
            "asset_type_id": world.asset_type.id,
            "name": uuid4().hex,
            "source_system_id": world.sources[index].id,
        },
    )
    assert response.status_code == (201 if allowed else 403), response.text
    # Read access remains independent of technical custody.
    assert world.client.get(f"/assets/{asset.id}").status_code == 200


@pytest.mark.parametrize("destination", [0, 6, 7, 8, None])
def test_reassignment_cannot_escape_custody(
    world: World, destination: int | None
) -> None:
    # A writable asset cannot be moved into a parent, sibling, unrelated or unassigned source.
    source_id = world.sources[destination].id if destination is not None else None
    asset = world.assets[1]
    response = world.client.patch(
        f"/assets/{asset.id}",
        json={"source_system_id": source_id, "description": "Must roll back"},
    )
    assert response.status_code == 403
    saved = world.client.get(f"/assets/{asset.id}").json()
    assert saved["source_system_id"] == world.sources[1].id
    assert saved["description"] is None


def test_reassignment_requires_both_sides_and_accepts_owned_destinations(
    world: World,
) -> None:
    # Destination custody cannot be used to pull an unauthorized asset into a writable branch.
    assert (
        world.client.patch(
            f"/assets/{world.assets[0].id}",
            json={"source_system_id": world.sources[1].id},
        ).status_code
        == 403
    )
    response = world.client.patch(
        f"/assets/{world.assets[1].id}", json={"source_system_id": world.sources[5].id}
    )
    assert response.status_code == 200
    assert response.json()["source_system_id"] == world.sources[5].id
    # No-source creation cannot inherit authority from an arbitrary application-domain request field.
    assert (
        world.client.post(
            "/assets",
            json={
                "asset_type_id": world.asset_type.id,
                "name": "Unscoped",
                "application_domain_id": world.domains[1].id,
            },
        ).status_code
        == 422
    )
    assert (
        world.client.post(
            "/assets", json={"asset_type_id": world.asset_type.id, "name": "No source"}
        ).status_code
        == 403
    )


def test_revocation_assignment_source_and_hierarchy_moves_are_live(
    world: World,
) -> None:
    # Resolve every decision from current database values, including changes in the same session.
    child, other = world.domains[2], world.domains[6]
    assert capability(world, world.assets[5].id)["edit"] is True
    world.db.execute(
        update(ApplicationDomain)
        .where(ApplicationDomain.id == child.id)
        .values(parent_application_domain_id=other.id)
    )
    world.db.commit()
    assert capability(world, world.assets[5].id)["edit"] is False
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=world.actor.id,
            application_domain_id=other.id,
            role=world.responsibility_role,
        )
    )
    world.db.commit()
    assert capability(world, world.assets[5].id)["edit"] is True
    world.db.execute(
        update(SourceSystem)
        .where(SourceSystem.id == world.sources[5].id)
        .values(application_domain_id=None)
    )
    world.db.commit()
    assert capability(world, world.assets[5].id)["edit"] is False
    world.db.execute(
        delete(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.user_id == world.actor.id
        )
    )
    world.db.commit()
    assert capability(world, world.assets[1].id)["edit"] is False
    assert (
        world.client.patch(
            f"/assets/{world.assets[1].id}", json={"description": "Revoked"}
        ).status_code
        == 403
    )


def test_custody_cannot_manage_sources_domains_users_or_metamodel(world: World) -> None:
    # Asset custody is not source administration, Application Domain ownership or platform authority.
    assert (
        world.client.patch(
            f"/source-systems/{world.sources[1].id}",
            json={"application_domain_id": world.domains[6].id},
        ).status_code
        == 403
    )
    assert (
        world.client.delete(f"/application-domains/{world.domains[1].id}").status_code
        == 403
    )
    assert (
        world.client.patch(
            f"/asset-types/{world.asset_type.id}", json={"name": "Escalated"}
        ).status_code
        == 403
    )
    assert (
        world.client.get(
            "/authorization/capabilities",
            params={
                "resource_type": "source_system",
                "resource_id": world.sources[1].id,
            },
        ).json()["edit"]
        is False
    )
    assert (
        world.client.get(
            "/authorization/capabilities",
            params={
                "resource_type": "source_system",
                "resource_id": world.sources[1].id,
            },
        ).json()["manage_assets"]
        is True
    )
    assert (
        world.client.get(
            "/authorization/capabilities",
            params={"resource_type": "technical_metadata"},
        ).json()["edit"]
        is False
    )
    world.db.execute(
        update(UserApplicationDomainResponsibility)
        .where(UserApplicationDomainResponsibility.user_id == world.actor.id)
        .values(role="application_domain_owner")
    )
    world.db.commit()
    assert capability(world, world.assets[1].id)["edit"] is False


def test_admin_keeps_global_asset_management_including_null_sources(
    world: World,
) -> None:
    # Administrator rights remain global and do not depend on custody or source assignment.
    world.actor = world.admin
    for asset in world.assets:
        assert capability(world, asset.id)["edit"] is True
        assert (
            world.client.patch(
                f"/assets/{asset.id}", json={"description": "Admin"}
            ).status_code
            == 200
        )
    assert (
        world.client.post(
            "/assets", json={"asset_type_id": world.asset_type.id, "name": "No source"}
        ).status_code
        == 201
    )


def test_attribute_and_relationship_writes_check_every_affected_asset(
    world: World,
) -> None:
    # Technical values and both ends of relationship edits stay inside canonical custody.
    definition = AssetAttributeType(
        asset_type_id=world.asset_type.id,
        code="custody_note",
        name="Custody note",
        data_type="string",
        is_active=True,
    )
    relationship_type = AssetRelationshipType(
        code=uuid4().hex, name="Custody relationship", is_active=True
    )
    world.db.add_all([definition, relationship_type])
    world.db.commit()
    writable, descendant, foreign = world.assets[1], world.assets[5], world.assets[0]
    assert (
        world.client.put(
            f"/assets/{writable.id}/attributes/custody_note", json={"value": "Safe"}
        ).status_code
        == 200
    )
    assert (
        world.client.put(
            f"/assets/{foreign.id}/attributes/custody_note", json={"value": "Forbidden"}
        ).status_code
        == 403
    )
    assert (
        world.client.delete(f"/assets/{foreign.id}/attributes/custody_note").status_code
        == 403
    )
    payload = {
        "relationship_type_id": relationship_type.id,
        "source_asset_id": writable.id,
        "target_asset_id": descendant.id,
    }
    created = world.client.post("/asset-relationships", json=payload)
    assert created.status_code == 201, created.text
    path = f"/asset-relationships/{created.json()['id']}"
    assert (
        world.client.patch(path, json={"target_asset_id": foreign.id}).status_code
        == 403
    )
    assert (
        world.client.get(f"/assets/{writable.id}/relationships").json()["items"][0][
            "target_asset"
        ]["id"]
        == descendant.id
    )
    assert (
        world.client.post(
            "/asset-relationships", json={**payload, "target_asset_id": foreign.id}
        ).status_code
        == 403
    )
    # Revoking the target domain also prevents updating or deleting an already published edge.
    world.db.execute(
        update(SourceSystem)
        .where(SourceSystem.id == descendant.source_system_id)
        .values(application_domain_id=None)
    )
    world.db.commit()
    assert (
        world.client.patch(path, json={"target_asset_id": writable.id}).status_code
        == 403
    )
    assert world.client.delete(path).status_code == 403


def test_legacy_lineage_scope_cannot_override_canonical_source_domain(
    world: World,
) -> None:
    # The legacy assignment endpoint must not create a second, conflicting authorization path.
    from app.assets.lineage_access import LineageSourceScope

    source, asset = world.sources[8], world.assets[8]
    world.db.add(
        LineageSourceScope(
            source_system_id=source.id, application_domain_id=world.domains[1].id
        )
    )
    world.db.commit()
    assert world.client.get(f"/assets/{asset.id}/lineage/write-access").json() is False
    assert capability(world, asset.id)["edit"] is False
    path = f"/lineage/source-scopes/{source.id}"
    payload = {"application_domain_id": world.domains[1].id}
    assert world.client.put(path, json=payload).status_code == 403
    custodian = world.actor
    world.actor = world.admin
    assert world.client.put(path, json=payload).status_code == 200
    world.actor = custodian
    assert world.client.get(f"/assets/{asset.id}/lineage/write-access").json() is True
    assert capability(world, asset.id)["edit"] is True
    # Canonical source changes revoke every write even if the compatibility row is unchanged.
    world.actor = world.admin
    assert (
        world.client.patch(
            f"/source-systems/{source.id}", json={"application_domain_id": None}
        ).status_code
        == 200
    )
    world.actor = custodian
    assert world.client.get(f"/assets/{asset.id}/lineage/write-access").json() is False
    assert capability(world, asset.id)["edit"] is False


def test_create_capabilities_are_source_specific_and_batch_reads_match(
    world: World,
) -> None:
    # Creation permission cannot be borrowed from a different Source System's domain.
    for index, source in enumerate(world.sources):
        result = world.client.get(
            "/authorization/capabilities",
            params={"resource_type": "data_asset", "source_system_id": source.id},
        )
        assert result.status_code == 200
        assert result.json()["create"] is (1 <= index <= 5)
    params = [
        ("resource_type", "data_asset"),
        *[("resource_ids", str(asset.id)) for asset in world.assets],
    ]
    page = world.client.get("/authorization/capabilities/batch", params=tuple(params))
    assert page.status_code == 200
    assert [item["capabilities"]["edit"] for item in page.json()["items"]] == [
        False,
        True,
        True,
        True,
        True,
        True,
        False,
        False,
        False,
    ]


def test_identity_type_and_system_managed_restrictions_are_preserved(
    world: World,
) -> None:
    # Both technical roles maintain metadata but must respect discovered identity and configured values.
    asset = world.assets[1]
    asset.origin = "discovered"
    asset.external_id = "discovered-stable"
    world.db.commit()
    path = f"/assets/{asset.id}"
    for field, value in (
        ("source_system_id", world.sources[2].id),
        ("external_id", "changed"),
        ("external_qualified_name", "changed"),
    ):
        assert world.client.patch(path, json={field: value}).status_code == 409
    assert (
        world.client.patch(path, json={"id": 9, "origin": "manual"}).status_code == 422
    )
    metadata = {
        "name": "Maintained",
        "display_name": "Readable",
        "description": "Definition",
        "status": "deprecated",
        "data_owner_id": world.admin.id,
        "external_url": "https://example.test/metadata",
        "metadata_json": {"system": "source-specific"},
    }
    response = world.client.patch(path, json=metadata)
    assert response.status_code == 200, response.text
    assert response.json()["metadata_json"] == metadata["metadata_json"]
    definition = AssetAttributeType(
        asset_type_id=world.asset_type.id,
        code="engineer_note",
        name="Note",
        data_type="string",
        is_active=True,
    )
    other_type = AssetType(code=uuid4().hex, name="Other", is_active=True)
    world.db.add_all([definition, other_type])
    world.db.commit()
    assert (
        world.client.patch(
            f"{path}/attributes", json={"values": {"engineer_note": "A value"}}
        ).status_code
        == 200
    )
    assert (
        world.client.patch(path, json={"asset_type_id": other_type.id}).status_code
        == 409
    )
    assert world.client.delete(f"{path}/attributes/engineer_note").status_code == 200
    assert (
        world.client.patch(path, json={"asset_type_id": other_type.id}).status_code
        == 200
    )


def test_revocation_preserves_independent_metadata_responsibility(world: World) -> None:
    # Removing Engineer or Custodian alone does not erase the same person's remaining role.
    other_role = (
        "data_engineer"
        if world.responsibility_role == "data_custodian"
        else "data_custodian"
    )
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=world.actor.id,
            application_domain_id=world.domains[1].id,
            role=other_role,
        )
    )
    world.db.commit()
    world.db.execute(
        delete(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.user_id == world.actor.id,
            UserApplicationDomainResponsibility.role == world.responsibility_role,
        )
    )
    world.db.commit()
    assert capability(world, world.assets[1].id)["edit"] is True
    world.db.execute(
        delete(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.user_id == world.actor.id
        )
    )
    world.db.commit()
    assert capability(world, world.assets[1].id)["edit"] is False
