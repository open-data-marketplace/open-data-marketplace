"""Use the established Source upserts for file observations under existing, eligible parents."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets import source_sync_service as sync
from app.assets.history_service import finalize_history_unit
from app.assets.model import Asset, AssetRelationshipType
from app.assets.source_metadata import provider_fields
from app.authorization.contribution_catalogue import (
    ContributionAction as CA,
)
from app.authorization.contribution_catalogue import (
    ContributionSubject as CS,
)
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.connectors.models import DiscoveredAsset
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_service import chain_for_name, resolve_asset
from app.unity_catalog.sql_warehouse.client import DatabricksSqlError
from app.unity_catalog.sql_warehouse.model import SqlExtractionPhase
from app.unity_catalog.sql_warehouse.persistence import eligible, fingerprint
from app.unity_catalog.sql_warehouse.schemas import SqlPhaseOutcome

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext


def apply_page(
    context: "RunContext",
    factory: Callable[[], Session],
    items: list[DiscoveredAsset],
    volume: str,
    page_number: int,
) -> int:
    # Page receipts share the worker transaction, so replay cannot double-count file observations.
    from app.source_systems.sync_service import _running

    phase = "filepage_" + fingerprint(volume)[:16] + "_" + str(page_number)
    with factory() as db, db.begin():
        run = _running(db, context.run_id, context.lease)
        db.info["scan_evaluation"] = context.evaluation
        payload_key = fingerprint(
            [context.connection_key, [item.model_dump(mode="json") for item in items]]
        )
        receipt = db.get(SqlExtractionPhase, (context.run_id, phase))
        if receipt is not None:
            if receipt.scope_key != payload_key:
                raise DatabricksSqlError("incomplete_results")
            count = (receipt.outcome or {}).get("matched", 0)
            if type(count) is not int or count < 0:
                raise DatabricksSqlError("incomplete_results")
            return count
        source = db.get_one(SourceSystem, context.source_id)
        kind = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        )
        if kind is None:
            raise DatabricksSqlError("incomplete_results")
        changed = []
        for item in items:
            parents = list(
                db.scalars(
                    select(Asset).where(
                        Asset.source_system_id == source.id,
                        Asset.external_qualified_name.collate("C")
                        == item.parent_external_qualified_name,
                    )
                )
            )
            parents = [
                parent for parent in parents if eligible(parent, source, context)
            ]
            if len(parents) != 1:
                raise DatabricksSqlError("incomplete_results")
            parent = parents[0]
            chain = chain_for_name(
                source,
                item.external_qualified_name,
                item.asset_type_code,
                container_kinds=context.namespace_kinds,
            )
            decision = evaluate(context.evaluation, chain, context.source_domain_id)
            if not decision.eligible:
                continue
            require_background_contribution(
                db,
                CA.MATERIALIZE,
                [ContributionScope(CS.CATALOG_SCAN, decision.domain_id)],
            )
            asset_type = sync.resolve_asset_type(db, item.asset_type_code)
            existing, external_id = context.policy.match_asset(
                db, source.id, context.run_id, item, parent, asset_type
            )
            metadata = dict(existing.metadata_json or {}) if existing else {}
            previous = metadata.get("_source_sync")
            previous = previous if isinstance(previous, dict) else {}
            owner: dict[str, JsonValue] = {
                **provider_fields(previous, item, new=existing is None),
                "connector_type": "unity_catalog",
                "scope_root": context.policy.scope_root(item.external_qualified_name),
                "container_type": parent.asset_type.code,
                "identity_base": context.policy.identity_base(item, external_id),
            }
            metadata["_source_sync"] = owner
            result = sync.upsert_asset_from_source(
                db,
                source_system=source,
                asset_type=asset_type,
                name=item.name,
                external_id=external_id,
                external_qualified_name=item.external_qualified_name,
                metadata_json=metadata,
                seen_at=context.started_at,
                matched=existing,
            )
            resolve_asset(
                result.asset,
                decision,
                context.scan_policy_id,
                parent.discovery_container_id,
            )
            sync.upsert_asset_relationship(
                db,
                relationship_type=kind,
                source=parent,
                target=result.asset,
                metadata_json={"origin": "source_sync", "source_system_id": source.id},
            )
            run.assets_discovered += 1
            if result.created:
                run.assets_created += 1
            elif result.changed:
                run.assets_updated += 1
            else:
                run.assets_unchanged += 1
            changed.append(result.asset.id)
        if changed:
            db.flush()
            finalize_history_unit(db, asset_ids=changed, seal_source_id=source.id)
        db.add(
            SqlExtractionPhase(
                run_id=context.run_id,
                phase=phase,
                scope_key=payload_key,
                outcome=SqlPhaseOutcome(
                    phase=phase,
                    status="succeeded",
                    records=len(items),
                    matched=len(changed),
                ).model_dump(mode="json"),
            )
        )

    return len(changed)
