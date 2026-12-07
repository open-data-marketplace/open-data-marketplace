"""Whole hierarchy moves preserve catalogue contracts on isolated PostgreSQL."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems import move_service
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.move_schemas import AssetMoveRequest, AssetMoveValidationRequest
from app.users.model import User


@pytest.fixture
def world(
    mysql_catalogue,
) -> Iterator[tuple[Session, User, SourceSystem, SourceSystem, list[Asset]]]:
    # Unique Sources isolate committed moves from other scenarios in this migrated test catalogue.
    isolated, _ = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        token = uuid4().hex
        admin = User(
            username=token,
            email=f"{token}@example.test",
            password="unused",
            role="admin",
        )
        source = SourceSystem(code=token, name=f"Finance {token}", source_type="other")
        target = SourceSystem(
            code=f"target_{token}", name=f"Enterprise {token}", source_type="other"
        )
        db.add_all([admin, source, target])
        db.flush()
        types = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
        assets = [
            Asset(
                name=name,
                asset_type_id=types[kind],
                source_system_id=source.id,
                external_id=f"{token}_{name}",
            )
            for name, kind in [
                ("finance_core", "catalog"),
                ("bronze_crm", "schema"),
                ("customers", "table"),
                ("id", "column"),
            ]
        ]
        db.add_all(assets)
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add_all(
            AssetRelationship(
                relationship_type_id=contains,
                source_asset_id=parent.id,
                target_asset_id=child.id,
            )
            for parent, child in zip(assets, assets[1:], strict=False)
        )
        db.commit()
        yield db, admin, source, target, assets
        db.rollback()


def command(db, admin, target, ids):
    # Confirmation uses the receipt returned for this exact actor and reviewed selection.
    review = move_service.preview(db, admin, ids)
    data = AssetMoveValidationRequest(
        asset_ids=ids, destination_source_system_id=target.id, token=review.token
    )
    checked = move_service.validate(db, admin, data)
    assert checked.valid and checked.validation_token is not None
    return AssetMoveRequest(
        **data.model_dump(), validation_token=checked.validation_token
    )


def test_catalog_move_preserves_children_links_history_and_domain(world):
    # Stable IDs preserve quality evidence and lineage while technical custody changes.
    from datetime import UTC, datetime

    from app.data_quality.model import DataQualityCheck
    from app.domains.model import Domain
    from app.source_systems.scan_model import DiscoveredContainer

    db, admin, source, target, assets = world
    domain = Domain(
        name=uuid4().hex, description="Governance", functional_owner_id=admin.id
    )
    db.add(domain)
    db.flush()
    source.data_domain_id = domain.id
    for asset in assets:
        asset.assignment_resolved_at = None
    quality = DataQualityCheck(asset_id=assets[2].id, name="Retained check")
    now = datetime.now(UTC).replace(tzinfo=None)
    inventory = DiscoveredContainer(
        source_system_id=source.id,
        kind="catalog",
        name="finance_core",
        canonical_identity="catalog:finance_core",
        qualified_name="finance_core",
        first_seen_at=now,
        last_seen_at=now,
        imported_asset_id=assets[0].id,
    )
    db.add_all([quality, inventory])
    db.commit()
    result = move_service.move(db, admin, command(db, admin, target, [assets[0].id]))
    db.expire_all()
    assert result.moved_count == 4
    for asset in assets:
        assert db.get_one(Asset, asset.id).source_system_id == target.id
        assert db.get_one(Asset, asset.id).effective_domain_id == domain.id
        assert (
            db.scalar(select(AssetHistory.id).where(AssetHistory.asset_id == asset.id))
            is not None
        )
    assert db.get_one(DiscoveredContainer, inventory.id).imported_asset_id is None
    assert db.get(DataQualityCheck, quality.id) is not None
    assert (
        len(
            list(
                db.scalars(
                    select(AssetRelationship.id).where(
                        AssetRelationship.source_asset_id.in_([a.id for a in assets])
                    )
                )
            )
        )
        == 3
    )


def test_schema_moves_only_its_subtree_and_disconnects_old_catalog(world):
    # Selecting a schema never moves its sibling or parent Catalog; lineage edges remain connected.
    db, admin, source, target, assets = world
    data_flow = db.scalar(
        select(AssetRelationshipType.id).where(
            AssetRelationshipType.code == "data_flow"
        )
    )
    peer = Asset(
        name="peer", asset_type_id=assets[2].asset_type_id, source_system_id=source.id
    )
    db.add(peer)
    db.flush()
    edge = AssetRelationship(
        relationship_type_id=data_flow,
        source_asset_id=peer.id,
        target_asset_id=assets[2].id,
    )
    db.add(edge)
    db.commit()
    result = move_service.move(db, admin, command(db, admin, target, [assets[1].id]))
    db.expire_all()
    assert result.moved_count == 3
    assert db.get_one(Asset, assets[0].id).source_system_id == source.id
    assert db.get_one(Asset, assets[1].id).source_system_id == target.id
    assert (
        db.scalar(
            select(AssetRelationship.id).where(
                AssetRelationship.source_asset_id == assets[0].id,
                AssetRelationship.target_asset_id == assets[1].id,
            )
        )
        is None
    )
    assert db.get(AssetRelationship, edge.id) is not None


def test_overlapping_selection_and_excluded_children_are_counted_once(world):
    # Scan visibility cannot omit physical children from an explicit Administrator move.
    db, admin, source, target, assets = world
    db.execute(
        update(Asset).where(Asset.id == assets[3].id).values(scan_eligible=False)
    )
    db.commit()
    review = move_service.preview(db, admin, [assets[0].id, assets[1].id, assets[0].id])
    assert [item.id for item in review.items] == [assets[0].id]
    assert review.asset_count == 4 and review.child_count == 3
    data = command(db, admin, target, [assets[0].id])
    assert data.token == review.token
    result = move_service.move(db, admin, data)
    assert result.moved_count == 4


def test_search_filters_before_pagination_and_includes_catalog_context(world):
    # Source, catalog and schema searches query all matches before a bounded page is returned.
    db, admin, source, _target, assets = world
    page = move_service.list_items(
        db, admin, source_id=source.id, search="finance_core", limit=1, offset=1
    )
    assert page.total == 2 and len(page.items) == 1
    assert page.items[0].catalog == "finance_core"
    assert page.items[0].child_count in (2, 3)
    assert (
        move_service.list_items(db, admin, source_id=source.id, kind="schema")
        .items[0]
        .id
        == assets[1].id
    )
    assert (
        move_service.list_items(db, admin, source_id=source.id, search="%").total == 0
    )


@pytest.mark.parametrize(
    "index,status", [(0, "queued"), (0, "running"), (1, "queued"), (1, "running")]
)
def test_scan_activity_blocks_move_without_mutation(world, index, status):
    # Waiting or executing work on either Source must stop before custody changes.
    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[0].id])
    db.add(
        SourceSystemSyncRun(
            source_system_id=[source.id, target.id][index],
            status=status,
            trigger_type="manual",
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 409
    assert db.get_one(Asset, assets[0].id).source_system_id == source.id


@pytest.mark.parametrize(
    "change", ["asset", "population", "edge", "token", "destination", "identity"]
)
def test_stale_review_and_conflicts_are_atomic(world, change):
    # No partial subtree is transferred when versions, topology or destination identities conflict.
    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[0].id])
    if change == "asset":
        assets[2].description = "Changed after review"
    elif change == "population":
        extra = Asset(
            name="new child",
            asset_type_id=assets[3].asset_type_id,
            source_system_id=source.id,
        )
        db.add(extra)
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add(
            AssetRelationship(
                relationship_type_id=contains,
                source_asset_id=assets[2].id,
                target_asset_id=extra.id,
            )
        )
    elif change == "edge":
        edge = db.scalar(
            select(AssetRelationship).where(
                AssetRelationship.target_asset_id == assets[3].id
            )
        )
        edge.source_asset_id = assets[1].id
    elif change == "token":
        data.token = "0" * 64
    elif change == "destination":
        target.is_active = False
    else:
        db.add(
            Asset(
                name="conflict",
                asset_type_id=assets[2].asset_type_id,
                source_system_id=target.id,
                external_id=assets[2].external_id,
            )
        )
    db.commit()
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 409
    db.expire_all()
    assert all(
        db.get_one(Asset, asset.id).source_system_id == source.id for asset in assets
    )


@pytest.mark.parametrize("index", [2, 3])
def test_tables_and_columns_are_not_selectable(world, index):
    # Direct table/column requests cannot bypass the allowed parent types.
    db, admin, _source, _target, assets = world
    with pytest.raises(HTTPException) as error:
        move_service.preview(db, admin, [assets[index].id])
    assert error.value.status_code == 422


def test_missing_asset_is_deliberate_404(world):
    # Removed selections receive an actionable contract response instead of an internal exception.
    db, admin, _source, _target, _assets = world
    with pytest.raises(HTTPException) as error:
        move_service.preview(db, admin, [2147483647])
    assert error.value.status_code == 404


def test_http_authorization_validation_and_success(world):
    # All overview, picker, preview and write endpoints enforce Administrator access server-side.
    db, admin, _source, target, assets = world
    client = TestClient(app)
    app.dependency_overrides[get_db] = lambda: db
    paths = ["/source-asset-moves", "/source-asset-moves/sources"]
    try:
        app.dependency_overrides[get_current_user] = lambda: User(
            id=admin.id, role="guest"
        )
        for path in paths:
            assert client.get(path).status_code == 403
        assert (
            client.post(
                "/source-asset-moves/preview", json={"asset_ids": [assets[0].id]}
            ).status_code
            == 403
        )
        app.dependency_overrides[get_current_user] = lambda: admin
        assert (
            client.post(
                "/source-asset-moves/preview", json={"asset_ids": []}
            ).status_code
            == 422
        )
        assert client.get("/source-asset-moves?kind=table").status_code == 422
        assert (
            client.get("/source-asset-moves/sources?search=" + target.name).status_code
            == 200
        )
        review = client.post(
            "/source-asset-moves/preview", json={"asset_ids": [assets[0].id]}
        )
        assert review.status_code == 200, review.text
        payload = {
            "asset_ids": [assets[0].id],
            "destination_source_system_id": target.id,
            "token": review.json()["token"],
        }
        app.dependency_overrides[get_current_user] = lambda: User(
            id=admin.id, role="guest"
        )
        assert (
            client.post("/source-asset-moves/validate", json=payload).status_code == 403
        )
        app.dependency_overrides[get_current_user] = lambda: admin
        assert client.post("/source-asset-moves", json=payload).status_code == 422
        validation = client.post("/source-asset-moves/validate", json=payload)
        assert validation.status_code == 200 and validation.json()["valid"]
        payload["validation_token"] = validation.json()["validation_token"]
        app.dependency_overrides[get_current_user] = lambda: User(
            id=admin.id, role="guest"
        )
        assert client.post("/source-asset-moves", json=payload).status_code == 403
        app.dependency_overrides[get_current_user] = lambda: admin
        response = client.post("/source-asset-moves", json=payload)
        assert response.status_code == 200 and response.json()["moved_count"] == 4
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("kind,detached", [("database", False), ("schema", True)])
def test_database_and_retained_unassigned_assets_can_move(world, kind, detached):
    # Retained catalogue roots without a Source can be adopted alongside existing database hierarchies.
    db, admin, source, target, _assets = world
    type_id = db.scalar(select(AssetType.id).where(AssetType.code == kind))
    root = Asset(
        name=f"adopt_{uuid4().hex}",
        asset_type_id=type_id,
        source_system_id=None if detached else source.id,
    )
    db.add(root)
    db.commit()
    result = move_service.move(db, admin, command(db, admin, target, [root.id]))
    db.expire_all()
    assert (
        result.moved_count == 1
        and db.get_one(Asset, root.id).source_system_id == target.id
    )


def test_multiple_source_selections_move_together(world):
    # A bulk move can consolidate independent hierarchies from several Sources without replacing identities.
    db, admin, _source, target, assets = world
    other = SourceSystem(code=uuid4().hex, name="Another origin", source_type="other")
    db.add(other)
    db.flush()
    schema = Asset(
        name="another_schema",
        asset_type_id=assets[1].asset_type_id,
        source_system_id=other.id,
    )
    db.add(schema)
    db.commit()
    result = move_service.move(
        db, admin, command(db, admin, target, [assets[0].id, schema.id])
    )
    assert result.moved_count == 5
    db.expire_all()
    assert db.get_one(Asset, schema.id).source_system_id == target.id


@pytest.mark.parametrize("fail", [False, True])
def test_large_hierarchy_batches_and_late_failure_are_atomic(world, monkeypatch, fail):
    # Every child moves across history windows; a late failure rolls back both prior windows and parent detachment.
    db, admin, source, target, assets = world
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    children = [
        Asset(
            name=f"column_{number}",
            asset_type_id=assets[3].asset_type_id,
            source_system_id=source.id,
        )
        for number in range(501)
    ]
    db.add_all(children)
    db.flush()
    db.add_all(
        AssetRelationship(
            relationship_type_id=contains,
            source_asset_id=assets[2].id,
            target_asset_id=child.id,
        )
        for child in children
    )
    db.commit()
    data = command(db, admin, target, [assets[1].id])
    original = move_service.finalize_history_unit
    calls = 0

    def finalize(session, **kwargs):
        # Fail after the first batch has written history but before the full move may commit.
        nonlocal calls
        calls += 1
        if fail and calls == 2:
            raise RuntimeError("late move failure")
        return original(session, **kwargs)

    monkeypatch.setattr(move_service, "finalize_history_unit", finalize)
    if fail:
        with pytest.raises(RuntimeError, match="late move failure"):
            move_service.move(db, admin, data)
    else:
        assert move_service.move(db, admin, data).moved_count == 504
    db.expire_all()
    for child in children:
        assert db.get_one(Asset, child.id).source_system_id == (
            source.id if fail else target.id
        )
    assert (
        db.scalar(
            select(AssetRelationship.id).where(
                AssetRelationship.source_asset_id == assets[0].id,
                AssetRelationship.target_asset_id == assets[1].id,
            )
        )
        is not None
    ) == fail


def test_ambiguous_external_parent_and_cross_source_children_are_rejected(world):
    # A shared child cannot silently abandon an outside parent when its selected hierarchy moves.
    db, admin, source, target, assets = world
    outside = Asset(
        name="outside",
        asset_type_id=assets[2].asset_type_id,
        source_system_id=source.id,
    )
    db.add(outside)
    db.flush()
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    db.add(
        AssetRelationship(
            relationship_type_id=contains,
            source_asset_id=outside.id,
            target_asset_id=assets[3].id,
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, command(db, admin, target, [assets[0].id]))
    assert error.value.status_code == 409


def test_domain_contribution_restriction_is_enforced(world, monkeypatch):
    # Administrator status never bypasses the existing contribution policy for affected Assets.
    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[0].id])

    def deny(*args, **kwargs):
        # Simulate the shared domain policy rejecting Asset changes.
        raise HTTPException(403, "Asset contributions are disabled")

    monkeypatch.setattr(move_service, "require_contribution", deny)
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 403
    assert db.get_one(Asset, assets[0].id).source_system_id == source.id


def test_old_parent_relationship_policy_is_enforced(world, monkeypatch):
    # Moving a Schema must respect the contribution policy of its former Catalog as well.
    from app.authorization.contribution_catalogue import ContributionAction as CA

    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[1].id])

    def deny_relationships(*args, **kwargs):
        # Allow Asset metadata edits but deny removal of governed containment links.
        if kwargs["action"] == CA.RELATIONSHIPS:
            raise HTTPException(403, "Catalog relationships are disabled")

    monkeypatch.setattr(move_service, "require_contribution", deny_relationships)
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 403
    assert db.get_one(Asset, assets[1].id).source_system_id == source.id


@pytest.mark.parametrize("kind", ["catalog", "schema", "database"])
@pytest.mark.parametrize("hidden", [False, True])
def test_validate_reports_existing_container_names_without_moving(world, kind, hidden):
    # Every container kind, including hidden destination inventory, blocks an ambiguous name.
    db, admin, source, target, assets = world
    type_id = db.scalar(select(AssetType.id).where(AssetType.code == kind))
    root = (
        assets[0]
        if kind == "catalog"
        else assets[1]
        if kind == "schema"
        else Asset(name="reporting", asset_type_id=type_id, source_system_id=source.id)
    )
    if kind == "database":
        db.add(root)
        db.commit()
    existing = Asset(
        name=root.name.upper(), asset_type_id=type_id, source_system_id=target.id
    )
    db.add(existing)
    db.commit()
    if hidden:
        db.execute(
            update(Asset).where(Asset.id == existing.id).values(scan_eligible=False)
        )
        db.commit()
    review = move_service.preview(db, admin, [root.id])
    result = move_service.validate(
        db,
        admin,
        AssetMoveValidationRequest(
            asset_ids=[root.id],
            destination_source_system_id=target.id,
            token=review.token,
        ),
    )
    assert not result.valid and result.validation_token is None
    assert any(
        conflict.kind == kind and conflict.name == root.name
        for conflict in result.conflicts
    )
    assert "already exists in" in result.conflicts[0].message
    assert db.get_one(Asset, root.id).source_system_id == source.id


def test_validation_checks_child_schema_names_inside_a_selected_catalog(world):
    # A conflict in an unselected descendant must still prevent its Catalog from being moved.
    db, admin, _source, target, assets = world
    db.add(
        Asset(
            name=assets[1].name,
            asset_type_id=assets[1].asset_type_id,
            source_system_id=target.id,
        )
    )
    db.commit()
    review = move_service.preview(db, admin, [assets[0].id])
    result = move_service.validate(
        db,
        admin,
        AssetMoveValidationRequest(
            asset_ids=[assets[0].id],
            destination_source_system_id=target.id,
            token=review.token,
        ),
    )
    assert not result.valid and result.conflicts[0].kind == "schema"


def test_name_conflicts_are_rechecked_after_successful_validation(world):
    # A competing change after Validate must fail atomically at the actual move boundary.
    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[0].id])
    db.add(
        Asset(
            name="FINÁNCE_CORE",
            asset_type_id=assets[0].asset_type_id,
            source_system_id=target.id,
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 409 and "already exists" in error.value.detail
    assert db.get_one(Asset, assets[0].id).source_system_id == source.id


def test_validation_receipt_cannot_be_forged_or_reused_for_another_destination(world):
    # A valid selection preview alone is insufficient to authorize a move.
    db, admin, source, target, assets = world
    data = command(db, admin, target, [assets[0].id])
    data.validation_token = "0" * 64
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 409 and "Validate" in error.value.detail
    data = command(db, admin, target, [assets[0].id])
    other = SourceSystem(
        code=uuid4().hex, name="Another destination", source_type="other"
    )
    db.add(other)
    db.commit()
    data.destination_source_system_id = other.id
    with pytest.raises(HTTPException) as error:
        move_service.move(db, admin, data)
    assert error.value.status_code == 409
    assert db.get_one(Asset, assets[0].id).source_system_id == source.id


def test_validation_rejects_duplicate_names_among_incoming_sources(world):
    # Combining two Sources cannot introduce two Catalogs with the same name into a third Source.
    db, admin, _source, target, assets = world
    other = SourceSystem(
        code=uuid4().hex,
        name=f"Duplicate name origin {uuid4().hex}",
        source_type="other",
    )
    db.add(other)
    db.flush()
    duplicate = Asset(
        name=assets[0].name,
        asset_type_id=assets[0].asset_type_id,
        source_system_id=other.id,
    )
    db.add(duplicate)
    db.commit()
    ids = [assets[0].id, duplicate.id]
    review = move_service.preview(db, admin, ids)
    result = move_service.validate(
        db,
        admin,
        AssetMoveValidationRequest(
            asset_ids=ids, destination_source_system_id=target.id, token=review.token
        ),
    )
    assert (
        not result.valid
        and "More than one selected catalog" in result.conflicts[0].message
    )


@pytest.mark.parametrize("role", [None, "guest", "central_data_steward"])
def test_all_move_endpoints_require_signed_in_administrator(world, role):
    # Neither catalogue readers nor central stewards may inspect or execute administrator moves.
    db, _admin, source, target, assets = world
    payload = {
        "asset_ids": [assets[0].id],
        "destination_source_system_id": target.id,
        "token": "a" * 64,
        "validation_token": "b" * 64,
    }
    app.dependency_overrides[get_db] = lambda: db
    if role is not None:
        actor = User(id=999999, username="reader", role=role)
        app.dependency_overrides[get_current_user] = lambda: actor
    try:
        with TestClient(app) as client:
            for method, suffix in [
                ("GET", ""),
                ("GET", "/sources"),
                ("POST", "/preview"),
                ("POST", "/validate"),
                ("POST", ""),
            ]:
                response = client.request(
                    method,
                    f"/source-asset-moves{suffix}",
                    json=payload if method == "POST" else None,
                )
                assert response.status_code == (401 if role is None else 403), (
                    response.text
                )
        assert all(
            db.get_one(Asset, asset.id).source_system_id == source.id
            for asset in assets
        )
    finally:
        app.dependency_overrides.clear()
