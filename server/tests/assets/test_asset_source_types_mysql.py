"""Connector-family filtering stays in SQL for rows, totals and quality summaries on isolated PostgreSQL."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.assets.service import list_asset_source_types, list_assets
from app.data_quality.service import list_overview
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_source_type_choices_require_browsable_assets(world, monkeypatch):
    # Empty Sources and retained Assets outside scan scope must not create misleading filter choices.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    db, _, admin, _, domains = world
    table = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table is not None
    sources = [
        SourceSystem(
            code="filter_" + uuid4().hex,
            name=kind,
            source_type=kind,
            data_domain_id=domains[0].id,
        )
        for kind in ["mongodb", "oracle", "databricks_unity_catalog", "postgresql"]
    ]
    db.add_all(sources)
    db.flush()
    assert list_asset_source_types(db) == []
    records = [
        Asset(
            name="filter_" + uuid4().hex,
            asset_type_id=table.id,
            source_system_id=sources[index].id,
            # Unity inventory must belong to a catalog admitted by its connection's Data Domain.
            external_qualified_name=qualified_name(
                sources[index].code, "main", "default", f"table_{index}"
            )
            if index == 2
            else None,
            origin="manual",
        )
        for index in [0, 0, 2, 3]
    ]
    # Manual, unconnected Assets do not imply any connector family.
    db.add_all(
        [*records, Asset(name="unconnected", asset_type_id=table.id, origin="manual")]
    )
    db.flush()
    records[-1].scan_eligible = False
    db.flush()
    expected = [
        {"code": "mongodb", "name": "MongoDB"},
        {"code": "unity_catalog", "name": "Unity Catalog (REST)"},
    ]
    assert [option.model_dump() for option in list_asset_source_types(db)] == expected
    # Both catalogue adapters use the same database-backed choices without revealing Source identities.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        with TestClient(app) as client:
            for path in ["/assets/source-types", "/public/assets/source-types"]:
                response = client.get(path)
                assert response.status_code == 200
                assert response.json() == expected
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("source_type", ["unity_catalog", "databricks_unity_catalog"])
def test_connector_aliases_share_pagination_counts_and_fallback_filter(
    world, source_type
):
    # Older Unity registrations belong to the same supported technology as newly configured ones.
    db, _, _, source, domains = world
    prefix = "asset-source-type-" + uuid4().hex
    table = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table is not None
    systems = [
        SourceSystem(
            code=prefix.replace("-", "_") + str(i),
            name=str(i),
            source_type=kind,
            data_domain_id=domains[0].id,
        )
        for i, kind in enumerate(
            ["unity_catalog", "databricks_unity_catalog", "mongodb"]
        )
    ]
    db.add_all(systems)
    db.flush()
    records = [
        Asset(
            name=prefix + str(i),
            asset_type_id=table.id,
            origin="manual",
            source_system_id=system.id if system else None,
            # Both stored Unity aliases use the same admitted physical namespace.
            external_qualified_name=qualified_name(
                system.code, "main", "default", f"table_{i}"
            )
            if system is not None
            and system.source_type in {"unity_catalog", "databricks_unity_catalog"}
            else None,
        )
        for i, system in enumerate([source, *systems, None])
    ]
    db.add_all(records)
    db.flush()
    expected = {records[1].id, records[2].id}
    pages = [
        list_overview(
            db, search=prefix, source_types=[source_type], offset=offset, limit=1
        )
        for offset in (0, 1)
    ]
    assert all(page.total == 2 and page.summary.total_assets == 2 for page in pages)
    assert {page.items[0].asset_record.id for page in pages} == expected
    fallback = list_assets(
        db,
        asset_type_ids=[table.id],
        statuses=["active"],
        source_system_ids=None,
        source_types=[source_type],
        search=prefix,
        offset=0,
        limit=25,
    )
    assert fallback.total == 2 and {asset.id for asset in fallback.items} == expected
    assert list_overview(db, search=prefix, source_types=["mongodb"]).total == 1
    assert (
        list_overview(db, search=prefix, source_types=["unsupported_connector"]).total
        == 0
    )
