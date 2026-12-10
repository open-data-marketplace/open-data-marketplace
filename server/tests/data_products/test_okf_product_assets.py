"""Verify publication marker eligibility and path exclusivity over real catalogue rows."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.data_products import publication_service as publication
from app.data_products import service
from app.data_products.detail_service import release_yaml
from app.data_products.odps_validation import parse_declaration
from app.data_products.okf_assets import require_bundle
from app.data_products.publication_schemas import (
    PublicationRequest,
    UiPublicationRequest,
)
from app.data_products.schemas import DataProductCreate, DataProductUpdate
from app.data_products.status import DataProductStatus
from app.source_systems.model import SourceSystemConnection
from app.users.model import User
from tests.data_products.test_product_asset_domains_mysql import (
    pytestmark as pytestmark,
)
from tests.data_products.test_product_asset_domains_mysql import world as world


def test_okf_bundles_share_product_flows_without_sharing_overlapping_claims(world):
    db, admin, domains, assets, original = world
    source = assets[0].source_system
    assert source is not None
    source.source_type = "unity_catalog"
    types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    base = f"unity_catalog://{source.code}/cat/schema/:volume:knowledge"

    def asset(kind, path, parent=None, *, status="active"):
        row = Asset(
            name=path.rsplit("/", 1)[-1].removeprefix(":volume:"),
            source_system_id=parent.source_system_id if parent else source.id,
            external_qualified_name=path,
            asset_type_id=types[kind],
            status=status,
        )
        db.add(row)
        db.flush()
        if parent is not None:
            db.add(
                AssetRelationship(
                    source_asset_id=parent.id,
                    target_asset_id=row.id,
                    relationship_type_id=contains,
                )
            )
        return row

    def markers(root, *, evidence_status="active"):
        asset("file", root.external_qualified_name + "/index.md", root)
        asset(
            "file",
            root.external_qualified_name + "/okf-validation.json",
            root,
            status=evidence_status,
        )

    volume = asset("volume", base)
    parent = asset("directory", base + "/claims", volume)
    child = asset("directory", base + "/claims/nested", parent)
    sibling = asset("directory", base + "/claims-history", volume)
    incomplete = asset("directory", base + "/incomplete", volume)
    split = asset("directory", base + "/split", volume)
    half = asset("directory", base + "/split/other", split)
    asset("file", base + "/split/index.md", split)
    asset("file", base + "/split/other/okf-validation.json", half)
    for root in (volume, parent, child, sibling):
        markers(root)
    markers(incomplete, evidence_status="missing")
    db.commit()

    def candidates(**options):
        return service.list_available_assets(
            None,
            db,
            search=options.pop("search", ""),
            asset_type_id=None,
            source_system_id=source.id,
            status=None,
            offset=0,
            limit=options.pop("limit", 20),
            domain_id=domains[0].id,
            data_format=options.pop("data_format", "unstructured"),
            **options,
        )

    listing = candidates()
    assert {row.id for row in listing.items} == {
        volume.id,
        parent.id,
        child.id,
        sibling.id,
    }
    assert candidates(search="cat.schema.knowledge", limit=1).total == 4
    assert candidates(search="claims/nested").items[0].id == child.id
    assert assets[0].id in {
        row.id for row in candidates(data_format="structured").items
    }

    # Permission-filtered rescans retain historical rows. Only fresh observations qualify for publication.
    prior = datetime(2026, 12, 8)
    current = prior + timedelta(days=1)
    descendants = list(
        db.scalars(
            select(Asset).where(
                Asset.source_system_id == source.id,
                Asset.external_qualified_name.startswith(base + "/"),
            )
        )
    )
    for row in [volume, *descendants]:
        row.last_seen_at = prior
    volume.last_seen_at = current
    parent.last_seen_at = current
    for row in descendants:
        if row.external_qualified_name == base + "/claims/index.md":
            row.last_seen_at = current
    db.flush()
    assert parent.id not in {row.id for row in candidates().items}
    assert child.id not in {row.id for row in candidates().items}
    for row in descendants:
        row.last_seen_at = current
    db.commit()
    assert parent.id in {row.id for row in candidates().items}
    assert child.id in {row.id for row in candidates().items}

    source_schema = asset("schema", base.rsplit("/", 1)[0])
    source_schema.last_seen_at = current + timedelta(days=1)
    db.flush()
    assert not candidates().items
    source_schema.last_seen_at = current
    db.commit()

    def create(*ids: int, status: DataProductStatus = "build"):
        return service.create_data_product(
            DataProductCreate(
                name=uuid4().hex,
                definition="Test OKF publication",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=admin.id,
                domain_id=domains[0].id,
                certification_status=False,
                status=status,
                data_format="unstructured",
                exposed_asset_ids=list(ids) or None,
            ),
            db,
            admin,
        )

    published = create(parent.id, status="published")
    assert published.current_published_version == "1.0.0"
    assert published.compatibility_status == "not_assessed"
    other_source = assets[1].source_system
    assert other_source is not None
    other_source.source_type = "unity_catalog"
    connection = SourceSystemConnection(
        source_system_id=source.id,
        connector_type="unity_catalog",
        host="catalogue.example.test",
        port=443,
        username="",
    )
    alias_connection = SourceSystemConnection(
        source_system_id=other_source.id,
        connector_type="unity_catalog",
        host="CATALOGUE.example.test",
        port=8443,
        username="",
    )
    alias_path = base.replace(f"//{source.code}/", f"//{other_source.code}/")
    other_volume = Asset(
        name=volume.name,
        asset_type_id=types["volume"],
        source_system_id=other_source.id,
        external_qualified_name=alias_path,
    )
    db.add_all((connection, alias_connection, other_volume))
    db.flush()
    markers(other_volume)
    db.flush()
    require_bundle(db, other_volume, None)
    alias_connection.port = connection.port
    db.flush()
    with pytest.raises(HTTPException) as alias_conflict:
        require_bundle(db, other_volume, None)
    assert alias_conflict.value.status_code == 409
    db.commit()
    assert {row.id for row in candidates(available_only=True).items} == {sibling.id}
    for conflicting in (child, volume):
        with pytest.raises(HTTPException) as rejection:
            create(conflicting.id)
        assert rejection.value.status_code == 409
    # Import uses the same canonical bundle, marker, family and output-format validation.
    receipt = release_yaml(published.id, "1.0.0", db, admin)
    assert {check.key for check in receipt.checks if check.status == "unknown"} == {
        "okf_evidence",
        "knowledge_compatibility",
    }
    first_yaml = receipt.yaml_text
    assert first_yaml is not None
    document = parse_declaration(first_yaml)
    assert (
        publication.extension(document["customProperties"])["data_format"]
        == "unstructured"
    )
    original_ports = document["outputPorts"]
    assert isinstance(original_ports, list) and isinstance(original_ports[0], dict)
    elements = publication.extension(original_ports[0]["customProperties"])["elements"]
    assert elements == [
        {
            "kind": "directory",
            "logical_name": "claims",
            "qualified_name": parent.external_qualified_name,
            "format": "okf",
            "entry_point": "index.md",
            "validation_evidence": "okf-validation.json",
        }
    ]

    def imported(bundle, **overrides):
        declaration = deepcopy(document)
        declaration["id"] = str(uuid4())
        ports = declaration["outputPorts"]
        assert isinstance(ports, list) and isinstance(ports[0], dict)
        profile = publication.extension(ports[0]["customProperties"])
        profile["elements"] = [
            {
                "kind": bundle.asset_type.code,
                "qualified_name": bundle.external_qualified_name,
                "format": "okf",
                "entry_point": "index.md",
                "validation_evidence": "okf-validation.json",
                **overrides,
            }
        ]
        return declaration

    for declaration in (
        imported(incomplete),
        imported(sibling, entry_point=None),
        imported(sibling, qualified_name=base + "/missing"),
        imported(sibling, kind="table"),
    ):
        with pytest.raises(HTTPException):
            publication.validate_publication(
                PublicationRequest(declaration=declaration), db, admin
            )
        db.rollback()
    with pytest.raises(HTTPException) as overlap:
        publication.validate_publication(
            PublicationRequest(declaration=imported(volume)), db, admin
        )
    assert overlap.value.status_code == 409
    db.rollback()
    assert publication.validate_publication(
        PublicationRequest(declaration=imported(sibling)), db, admin
    ).exposed_asset_ids == [sibling.id]
    db.rollback()

    revision = UiPublicationRequest(
        version="1.1.0",
        expected_current_version="1.0.0",
        exposed_asset_ids=[parent.id, child.id, volume.id],
    )
    review = publication.validate_ui_publication(published.id, revision, db, admin)
    assert review.comparison.minimum_version_category == "minor"
    assert (
        sum(change.code == "OKF_BUNDLE_ADDED" for change in review.comparison.changes)
        == 2
    )
    publication.publish_ui(
        published.id,
        revision.model_copy(
            update={"expected_revision": review.expected_revision, "confirmed": True}
        ),
        db,
        admin,
    )
    assert release_yaml(published.id, "1.0.0", db, admin).yaml_text == first_yaml
    second_yaml = release_yaml(published.id, "1.1.0", db, admin).yaml_text
    assert second_yaml is not None
    second = parse_declaration(second_yaml)
    assert second["version"] == "1.1.0"
    major = publication.validate_ui_publication(
        published.id,
        UiPublicationRequest(
            version="2.0.0", new_major=True, exposed_asset_ids=[child.id]
        ),
        db,
        admin,
    )
    assert major.comparison.minimum_version_category == "major"
    assert (
        sum(change.code == "OKF_BUNDLE_REMOVED" for change in major.comparison.changes)
        == 2
    )
    db.rollback()
    with pytest.raises(HTTPException):
        service.update_data_product(
            published.id, DataProductUpdate(data_format="structured"), db, admin
        )

    service.link_asset(original.id, assets[0].id, db, admin)
    with pytest.raises(HTTPException):
        service.update_data_product(
            original.id, DataProductUpdate(data_format="unstructured"), db, admin
        )
    switched = service.update_data_product(
        original.id,
        DataProductUpdate(
            data_format="unstructured", clear_assets_for_format_change=True
        ),
        db,
        admin,
    )
    assert switched.data_format == "unstructured"

    # A parent and its descendant are different Asset rows. Exercise simultaneous claims.
    another_volume = asset("volume", base + "-race")
    nested = asset("directory", base + "-race/nested", another_volume)
    markers(another_volume)
    markers(nested)
    db.commit()
    competing_products = [create().id for _ in range(2)]
    bind, admin_id = db.get_bind(), admin.id
    barrier = Barrier(2)

    def claim(pair):
        product_id, asset_id = pair
        with Session(bind) as independent:
            actor = independent.get_one(User, admin_id)
            barrier.wait(timeout=10)
            try:
                service.link_asset(product_id, asset_id, independent, actor)
            except HTTPException as error:
                return error.status_code
            return 201

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(
            pool.map(
                claim,
                zip(competing_products, [another_volume.id, nested.id], strict=True),
            )
        )
    assert sorted(outcomes) == [201, 409]
