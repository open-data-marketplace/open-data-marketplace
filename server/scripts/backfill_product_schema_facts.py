"""One-off backfill of schema facts for Assets exposed by Data Products.

Release compatibility reads schema facts from the top level of an Asset's metadata.
Connector syncs keep them under `_source_sync`, and synthetic demo tables never had
them, so version bumps on those Data Products were reported as unproven.

Dry run by default; pass --apply to write.
"""

import argparse
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

import app.main  # noqa: F401  Registers every ORM model before queries run.
from app.assets.history_service import finalize_history_unit, stage_existing
from app.assets.model import Asset
from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import SessionLocal
from app.data_products.model import DataProductAsset
from app.data_products.release_compatibility import connector_schema_facts
from app.source_systems.model import SourceSystem


def desired_facts(asset: Asset, kind: str) -> dict[str, Any]:
    metadata = asset.metadata_json or {}
    sync = metadata.get("_source_sync")
    wanted: dict[str, Any] = {}
    if isinstance(sync, dict):
        wanted = connector_schema_facts(metadata, kind)
    elif metadata.get("synthetic_demo_asset") and kind in ("table", "view"):
        # Demo tables have no physical source: record them as declaring no keys or constraints.
        wanted = {
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        }
    # Never overwrite a fact that is already present.
    return {k: v for k, v in wanted.items() if k not in metadata}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    updated = 0
    with SessionLocal() as db:
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        assets = db.scalars(
            select(Asset)
            .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
            .distinct()
            .order_by(Asset.id)
        ).all()
        if args.apply:
            # One atomic backfill can cross Sources: acquire every Source fence before any Asset lock.
            source_ids = {
                asset.source_system_id
                for asset in assets
                if asset.source_system_id is not None
            }
            if source_ids:
                list(
                    db.scalars(
                        select(SourceSystem)
                        .where(SourceSystem.id.in_(source_ids))
                        .order_by(SourceSystem.id)
                        .with_for_update(of=SourceSystem)
                        .execution_options(populate_existing=True)
                    )
                )
        for asset in assets:
            if args.apply:
                expected_source = asset.source_system_id
                current = db.get(
                    Asset,
                    asset.id,
                    with_for_update={"of": Asset},
                    populate_existing=True,
                    execution_options={"include_excluded_assets": True},
                )
                if current is None or current.source_system_id != expected_source:
                    raise RuntimeError(
                        "A backfill Asset or its Source changed concurrently; retry"
                    )
                asset = current
            kind = asset.asset_type.code
            additions = desired_facts(asset, kind)
            if not additions:
                continue
            updated += 1
            print(f"asset {asset.id} {kind} {asset.name}: +{sorted(additions)}")
            if args.apply:
                stage_existing(db, asset, change_source="system")
                asset.metadata_json = {**(asset.metadata_json or {}), **additions}
                flag_modified(asset, "metadata_json")
                if updated % 500 == 0:
                    finalize_history_unit(db)
        if args.apply:
            finalize_history_unit(db)
            db.commit()
        else:
            db.rollback()
    print(f"{'Updated' if args.apply else 'Would update'} {updated} assets")


if __name__ == "__main__":
    main()
