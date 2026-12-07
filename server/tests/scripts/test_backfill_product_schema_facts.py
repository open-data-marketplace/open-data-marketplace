"""Maintenance backfill preserves dry-run, Source fencing and semantic evidence."""

import sys

from sqlalchemy import event, select

from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetType
from app.data_products.model import DataProduct, DataProductAsset
from app.source_systems.model import SourceSystem
from scripts import backfill_product_schema_facts as backfill
from tests.source_systems.test_scan_policy_mysql import world as world


def test_backfill_is_dry_by_default_atomic_and_repeatable_across_sources(
    world, monkeypatch, capsys
):
    db, factory, actor, source, domains = world
    other = SourceSystem(
        code=f"backfill_{source.id}",
        name="Backfill sibling",
        source_type="mysql",
        data_domain_id=domains[0].id,
    )
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    product = DataProduct(
        name="Backfill Product",
        definition="Fixture-owned technical outputs",
        type="source-system aligned",
        update_frequency="daily",
        data_product_owner_id=actor.id,
        domain_id=domains[0].id,
        certification_status=False,
    )
    db.add_all([other, product])
    db.flush()
    # Asset IDs deliberately encounter the later Source first.
    assets = [
        Asset(
            asset_type_id=kind.id,
            source_system_id=owner.id,
            name=f"backfill-{owner.id}",
            metadata_json={"synthetic_demo_asset": True},
        )
        for owner in (other, source)
    ]
    db.add_all(assets)
    db.flush()
    links = [
        DataProductAsset(data_product_id=product.id, asset_id=asset.id)
        for asset in assets
    ]
    db.add_all(links)
    db.commit()
    identifiers = [asset.id for asset in assets]
    monkeypatch.setattr(backfill, "SessionLocal", factory)
    monkeypatch.setattr(sys, "argv", ["backfill_product_schema_facts"])
    backfill.main()
    assert "Would update 2 assets" in capsys.readouterr().out
    db.expire_all()
    assert all(
        asset.metadata_json == {"synthetic_demo_asset": True} for asset in assets
    )
    assert (
        list(
            db.scalars(
                select(AssetHistory).where(AssetHistory.asset_id.in_(identifiers))
            )
        )
        == []
    )

    locks = []

    def statement(_connection, _cursor, sql, *_args):
        if "FOR UPDATE" not in sql:
            return
        if "FROM source_system " in sql:
            assert "ORDER BY source_system.id" in sql
            locks.append("source")
        elif "FROM asset " in sql:
            locks.append("asset")

    monkeypatch.setattr(sys, "argv", ["backfill_product_schema_facts", "--apply"])
    event.listen(factory.kw["bind"], "before_cursor_execute", statement)
    try:
        backfill.main()
    finally:
        event.remove(factory.kw["bind"], "before_cursor_execute", statement)
    assert locks[0] == "source" and locks.count("source") == 1
    assert len(locks) >= 3 and set(locks[1:]) == {"asset"}
    assert "Updated 2 assets" in capsys.readouterr().out
    db.expire_all()
    rows = list(
        db.scalars(select(AssetHistory).where(AssetHistory.asset_id.in_(identifiers)))
    )
    assert len(rows) == 2
    assert all(row.actor_id == "internal-maintenance" for row in rows)
    assert all(row.change_source == "system" for row in rows)
    assert all(row.revision_number == 1 for row in rows)
    assert all(
        "synthetic_demo_asset" not in str(row.previous_state_json) for row in rows
    )
    assert all(
        asset.metadata_json is not None and asset.metadata_json["indexes"] == []
        for asset in assets
    )
    backfill.main()
    assert "Updated 0 assets" in capsys.readouterr().out

    # Membership/claim trigger changes do not become semantic Asset history.
    for link in links:
        db.delete(link)
    db.commit()
    assert (
        len(
            list(
                db.scalars(
                    select(AssetHistory).where(AssetHistory.asset_id.in_(identifiers))
                )
            )
        )
        == 2
    )
