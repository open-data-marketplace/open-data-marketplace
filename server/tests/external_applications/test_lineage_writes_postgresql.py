"""Application lineage validates both identities, domain ownership and producer boundaries."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_applications import lineage_write_service
from app.external_applications.lineage_write_schemas import ApplicationLineageEndpoint
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.domain_responsibility import UserDomainResponsibility
from tests.external_applications.test_catalog_reads_mysql import catalogue as catalogue
from tests.external_applications.test_catalog_reads_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_catalog_reads_mysql import transport as transport
from tests.external_applications.test_catalog_reads_mysql import world as world

PATH = "/application/lineage/edges"


def test_qualified_name_is_revalidated_after_endpoint_lock(
    world, transport, lineage, monkeypatch
):
    # A rename between planning and locking must not attach an exact-name request to the old locator.
    _application, headers, rows, _flow = lineage
    original = lineage_write_service.locked_assets
    qualified_name = rows["source"].external_qualified_name

    def renamed(db, identifiers, actor):
        # Model a committed catalogue rename after initial endpoint resolution.
        world.db.execute(
            update(Asset)
            .where(Asset.id == rows["source"].id)
            .values(external_qualified_name=uuid4().hex)
        )
        world.db.commit()
        return original(db, identifiers, actor)

    monkeypatch.setattr(lineage_write_service, "locked_assets", renamed)
    response = transport.put(
        PATH,
        headers=headers,
        json=body(rows) | {"source": {"qualified_name": qualified_name}},
    )
    assert response.status_code == 409, response.text
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(
                AssetRelationship.source_asset_id == rows["source"].id,
                AssetRelationship.target_asset_id == rows["target"].id,
            )
        )
        == 0
    )


@pytest.fixture
def lineage(world, catalogue):
    # Each new application write grant is selected explicitly; no Product grant provides lineage authority.
    (
        product,
        root,
        _document,
        application,
        _credential,
        headers,
        foreign,
        _glossaries,
    ) = catalogue
    application.permissions = sorted(
        {*application.permissions, "lineage_read", "lineage_write"}
    )
    domain = world.db.get(Domain, product.domain_id)
    assert domain is not None
    kinds = dict(world.db.execute(select(AssetType.code, AssetType.id)).all())
    flow = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    assert flow is not None
    source = SourceSystem(
        code=uuid4().hex, name=uuid4().hex, source_type="mysql", is_active=True
    )
    world.db.add(source)
    world.db.flush()
    rows = {}
    for label, scope, owner, kind in [
        ("source", product.domain_id, None, "table"),
        ("target", product.domain_id, None, "table"),
        ("unassigned", None, None, "table"),
        ("owner_fallback", None, domain.functional_owner_id, "table"),
        ("foreign", foreign.id, domain.functional_owner_id, "table"),
        ("column", product.domain_id, None, "column"),
        ("catalog", product.domain_id, None, "catalog"),
    ]:
        asset = Asset(
            name=f"{label}_{uuid4().hex}",
            asset_type_id=kinds[kind],
            source_system_id=source.id,
            external_qualified_name=f"Finance.{label}.{uuid4().hex}",
            data_domain_id=scope,
            data_owner_id=owner,
            data_owner_since=datetime.now(UTC).replace(tzinfo=None) if owner else None,
            origin="manual",
            status="active",
        )
        world.db.add(asset)
        rows[label] = asset
    world.db.commit()
    return application, headers, rows, flow


def body(rows, source="source", target="target"):
    # Stable endpoint IDs make subsequent assertions independent of display names.
    return {
        "source": {"asset_id": rows[source].id},
        "target": {"asset_id": rows[target].id},
        "description": "Finance transformation",
    }


@pytest.mark.parametrize(
    "source_name,target_name",
    [(False, False), (True, False), (False, True), (True, True)],
)
def test_all_mixed_id_and_qualified_name_forms_share_one_edge(
    world, transport, lineage, source_name, target_name
):
    # All four selector combinations resolve to the same canonical directed edge and application actor.
    application, headers, rows, _flow = lineage
    data = body(rows)
    for side, use_name in (("source", source_name), ("target", target_name)):
        if use_name:
            data[side] = {"qualified_name": rows[side].external_qualified_name}
    response = transport.put(PATH, headers=headers, json=data)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert saved["source"]["id"] == rows["source"].id
    assert saved["target"]["id"] == rows["target"].id
    retry = transport.put(PATH, headers=headers, json=body(rows))
    assert retry.status_code == 200, retry.text
    assert retry.json()["id"] == saved["id"]
    assert retry.json()["updated_at"] == saved["updated_at"]
    changed = transport.put(
        PATH,
        headers=headers,
        json=body(rows) | {"description": "Reviewed transformation"},
    )
    assert changed.status_code == 200
    read = transport.get(f"{PATH}/{saved['id']}", headers=headers)
    assert read.json()["description"] == "Reviewed transformation"
    assert read.json()["application_id"] == application.id
    graph = transport.get(
        f"/application/assets/{rows['source'].id}/lineage", headers=headers
    )
    assert graph.status_code == 200, graph.text
    assert any(
        edge["source_asset_id"] == rows["source"].id
        and edge["target_asset_id"] == rows["target"].id
        for edge in graph.json()["edges"]
    )
    world.db.expire_all()
    assert (
        world.db.scalar(
            select(AuditRecord.id)
            .where(
                AuditRecord.application_id == application.id,
                AuditRecord.object_type == "asset_relationship",
                AuditRecord.object_id == str(saved["id"]),
            )
            .limit(1)
        )
        is not None
    )


@pytest.mark.parametrize(
    "target,expected",
    [
        ("owner_fallback", 200),
        ("unassigned", 404),
        ("foreign", 404),
        ("column", 422),
        ("catalog", 422),
        ("source", 422),
    ],
)
def test_both_endpoints_require_domain_and_valid_type_pair(
    world, transport, lineage, target, expected
):
    # A domain role cannot override foreign assignment; unowned Assets and invalid technical pairs stay disconnected.
    _application, headers, rows, _flow = lineage
    response = transport.put(PATH, headers=headers, json=body(rows, target=target))
    assert response.status_code == expected, response.text
    if expected == 200:
        assert (
            transport.get(
                f"{PATH}/{response.json()['id']}", headers=headers
            ).status_code
            == 200
        )
    else:
        assert (
            world.db.scalar(
                select(func.count())
                .select_from(AssetRelationship)
                .where(
                    AssetRelationship.source_asset_id == rows["source"].id,
                    AssetRelationship.target_asset_id == rows[target].id,
                )
            )
            == 0
        )


def test_locator_validation_and_ambiguity_never_guess(world, transport, lineage):
    # Both supplied selectors must agree; names are exact and Source identity can disambiguate duplicates.
    _application, headers, rows, _flow = lineage
    data = body(rows)
    data["source"]["qualified_name"] = rows["target"].external_qualified_name
    assert transport.put(PATH, headers=headers, json=data).status_code == 404
    data["source"] = {"qualified_name": rows["source"].external_qualified_name.lower()}
    assert transport.put(PATH, headers=headers, json=data).status_code == 404
    second = Asset(
        name=uuid4().hex,
        asset_type_id=rows["source"].asset_type_id,
        data_domain_id=rows["source"].data_domain_id,
        external_qualified_name=rows["source"].external_qualified_name,
        origin="manual",
    )
    world.db.add(second)
    world.db.commit()
    data["source"] = {"qualified_name": rows["source"].external_qualified_name}
    assert transport.put(PATH, headers=headers, json=data).status_code == 409
    data["source"]["source_system_id"] = rows["source"].source_system_id
    assert transport.put(PATH, headers=headers, json=data).status_code == 200
    for invalid in (
        {},
        {"source_system_id": 1},
        {"asset_id": True},
        {"qualified_name": " "},
    ):
        with pytest.raises(ValueError):
            ApplicationLineageEndpoint.model_validate(invalid)


@pytest.mark.parametrize(
    "metadata",
    [
        {"origin": "manual", "description": "Human evidence"},
        {"origin": "source_lineage", "description": "Human evidence"},
        {
            "origin": "external_application",
            "application_id": 999999,
            "description": "Human evidence",
        },
    ],
)
def test_other_producers_cannot_be_adopted_or_deleted(
    world, transport, lineage, metadata
):
    # An existing human/provider edge cannot be claimed through the application write grant.
    _application, headers, rows, flow = lineage
    edge = AssetRelationship(
        relationship_type_id=flow.id,
        source_asset_id=rows["source"].id,
        target_asset_id=rows["target"].id,
        metadata_json=metadata,
    )
    world.db.add(edge)
    world.db.commit()
    assert transport.put(PATH, headers=headers, json=body(rows)).status_code == 409
    assert transport.get(f"{PATH}/{edge.id}", headers=headers).status_code == 404
    assert transport.delete(f"{PATH}/{edge.id}", headers=headers).status_code == 404
    world.db.refresh(edge)
    assert edge.metadata_json is not None
    assert edge.metadata_json["description"] == "Human evidence"


def test_own_edge_retraction_and_revoked_grants(world, transport, lineage):
    # Independent write grants are live, and retraction preserves the underlying Assets.
    application, headers, rows, _flow = lineage
    saved = transport.put(PATH, headers=headers, json=body(rows)).json()
    application.permissions = [
        p for p in application.permissions if p != "lineage_write"
    ]
    world.db.commit()
    assert transport.put(PATH, headers=headers, json=body(rows)).status_code == 403

    assert transport.delete(f"{PATH}/{saved['id']}", headers=headers).status_code == 403
    assert transport.get(f"{PATH}/{saved['id']}", headers=headers).status_code == 200
    application.permissions = [*application.permissions, "lineage_write"]
    world.db.commit()
    assert transport.delete(f"{PATH}/{saved['id']}", headers=headers).status_code == 204
    assert transport.get(f"{PATH}/{saved['id']}", headers=headers).status_code == 404
    assert world.db.get(Asset, rows["source"].id) is not None


def test_inherited_owner_fallback_and_membership_loss(world, transport, lineage):
    # Unassigned Columns can inherit a valid Data Owner, but no authority survives removal from the domain roster.
    application, headers, rows, _flow = lineage
    contains = world.db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    child = rows["unassigned"]
    child.asset_type_id = rows["column"].asset_type_id
    world.db.add(
        AssetRelationship(
            relationship_type_id=contains,
            source_asset_id=rows["owner_fallback"].id,
            target_asset_id=child.id,
        )
    )
    world.db.commit()
    saved = transport.put(
        PATH, headers=headers, json=body(rows, source="unassigned", target="column")
    )
    assert saved.status_code == 200, saved.text
    # Owner assignment is not rewritten into the domain merely because lineage was connected.
    world.db.refresh(child)
    assert child.data_domain_id is None and child.data_owner_id is None
    rows["owner_fallback"].data_owner_id = None
    rows["owner_fallback"].data_owner_since = None
    world.db.commit()
    assert (
        transport.get(f"{PATH}/{saved.json()['id']}", headers=headers).status_code
        == 404
    )


def test_responsibility_roster_fallback_is_exact_not_platform_role(
    world, transport, lineage
):
    # An administrator account needs an explicit owner-domain link, just like any other human owner.
    application, headers, rows, _flow = lineage
    domain = world.db.get(Domain, application.domain_id)
    owner = (
        world.owner if domain.functional_owner_id != world.owner.id else world.requester
    )
    rows["owner_fallback"].data_owner_id = owner.id
    rows["owner_fallback"].data_owner_since = datetime.now(UTC).replace(tzinfo=None)
    existing = world.db.scalar(
        select(UserDomainResponsibility).where(
            UserDomainResponsibility.user_id == owner.id,
            UserDomainResponsibility.domain_id == application.domain_id,
        )
    )
    if existing is not None:
        world.db.delete(existing)
    world.db.commit()
    assert (
        transport.put(
            PATH, headers=headers, json=body(rows, target="owner_fallback")
        ).status_code
        == 404
    )
    responsibility = UserDomainResponsibility(
        user_id=owner.id, domain_id=application.domain_id, role="steward"
    )
    world.db.add(responsibility)
    world.db.commit()
    saved = transport.put(
        PATH, headers=headers, json=body(rows, target="owner_fallback")
    )
    assert saved.status_code == 200, saved.text
    world.db.delete(responsibility)
    world.db.commit()
    assert (
        transport.get(f"{PATH}/{saved.json()['id']}", headers=headers).status_code
        == 404
    )


def test_provider_evidence_prevents_retraction_and_extra_metadata_survives(
    world, transport, lineage
):
    # A provider may independently confirm an application edge; application retraction cannot erase that evidence.
    _application, headers, rows, _flow = lineage
    saved = transport.put(PATH, headers=headers, json=body(rows)).json()
    edge = world.db.get(AssetRelationship, saved["id"])
    edge.metadata_json = edge.metadata_json | {
        "retained_context": "Independent context"
    }
    run = SourceSystemSyncRun(
        source_system_id=rows["source"].source_system_id,
        trigger_type="api",
        status="succeeded",
    )
    world.db.add(run)
    world.db.flush()
    now = datetime.now(UTC).replace(tzinfo=None)
    observation = SourceLineageObservation(
        source_system_id=run.source_system_id,
        provider="fixture",
        observation_key=uuid4().hex,
        relationship_id=edge.id,
        upstream_asset_id=rows["source"].id,
        downstream_asset_id=rows["target"].id,
        first_seen_at=now,
        last_seen_at=now,
        first_run_id=run.id,
        last_run_id=run.id,
        coverage="partial",
    )
    world.db.add(observation)
    world.db.commit()
    assert (
        transport.put(
            PATH, headers=headers, json=body(rows) | {"description": "Updated"}
        ).status_code
        == 200
    )
    world.db.refresh(edge)
    assert edge.metadata_json["retained_context"] == "Independent context"
    assert transport.delete(f"{PATH}/{edge.id}", headers=headers).status_code == 409
    assert world.db.get(SourceLineageObservation, observation.id) is not None


def test_contribution_pause_and_scan_exclusion_block_writes(world, transport, lineage):
    # Endpoint validity and contribution availability are rechecked before a graph mutation.
    application, headers, rows, _flow = lineage
    world.db.execute(
        update(Asset).where(Asset.id == rows["target"].id).values(scan_eligible=False)
    )
    world.db.commit()
    assert transport.put(PATH, headers=headers, json=body(rows)).status_code == 404
    world.db.execute(
        update(Asset).where(Asset.id == rows["target"].id).values(scan_eligible=True)
    )
    settings = world.db.get(DomainFeatureScope, application.domain_id)
    if settings is None:
        settings = DomainFeatureScope(domain_id=application.domain_id)
        world.db.add(settings)
    settings.catalogue_foundation_enabled = False
    world.db.commit()
    assert transport.put(PATH, headers=headers, json=body(rows)).status_code == 403
