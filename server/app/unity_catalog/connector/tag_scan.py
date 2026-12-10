"""Synchronize direct tags for canonical Unity assets observed in this run."""

from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import asdict
from functools import partial
from time import monotonic
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorError,
)
from app.source_systems.execution_lease import retry_unit
from app.source_systems.scan_context import RunContext, SyncFailure
from app.source_systems.telemetry import coordination_metric
from app.source_systems.worker_activity import current as current_activity
from app.source_systems.worker_activity import state
from app.tags.models import Tag, TagAssignment
from app.tags.source_assignments import TagBatch, reconcile_assets
from app.tags.validation import validate_name
from app.unity_catalog.configuration import databricks_host
from app.unity_catalog.connector.mapping import (
    UnityCatalogSyncPolicy,
    provider_table_name,
)

if TYPE_CHECKING:
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector

ENTITY_TYPES = {
    "catalog": "catalogs",
    "schema": "schemas",
    "table": "tables",
    "view": "tables",
    "column": "columns",
    "volume": "volumes",
}


def supports_tags(context: RunContext) -> bool:
    # OSS exposes no Databricks entity tag assignment API.
    return context.job_kind == "sync" and databricks_host(context.configuration.host)


def synchronize_tags(
    context: RunContext,
    connector: "UnityCatalogMetadataConnector",
    factory: Callable[[], Session],
    require_owner: Callable[[], None],
    should_stop: Callable[[], bool],
) -> None:
    policy = context.policy
    if not isinstance(policy, UnityCatalogSyncPolicy):
        raise SyncFailure(
            "tag_identity_unavailable", "Unity Catalog tag identity is unavailable"
        )
    source_id = context.source_id
    failures: Counter[str] = Counter()
    after = 0

    def snapshot(
        entity_type: str, parts: tuple[str, ...]
    ) -> dict[str, str | None] | str:
        # Keep permission/transport failures distinct from a completed empty list.
        try:
            return connector.read_tags(entity_type, provider_table_name(list(parts)))
        except (ConnectorAuthenticationError, ConnectorCancelledError):
            raise
        except ConnectorError as error:
            return type(error).__name__

    def persist(snapshots: dict[int, dict[str, str | None]]) -> TagBatch:
        with factory() as db, db.begin():
            from app.source_systems.sync_service import _running

            # Ownership and the application commit share the same transaction.
            _running(db, context.run_id, context.lease)
            db.info["scan_commit_purpose"] = "application"
            return reconcile_assets(db, source_id, snapshots)

    with ThreadPoolExecutor(max_workers=8) as pool:
        while True:
            require_owner()
            if should_stop():
                raise SyncFailure(
                    "worker_shutdown",
                    "Worker stopped during Unity Catalog tag scanning",
                )
            with factory() as db:
                rows = db.execute(
                    select(Asset.id, AssetType.code, Asset.external_qualified_name)
                    .join(AssetType)
                    .where(
                        Asset.id > after,
                        Asset.source_system_id == source_id,
                        Asset.last_seen_at == context.started_at,
                        Asset.origin == "discovered",
                        Asset.scan_eligible.is_(True),
                        AssetType.code.in_(ENTITY_TYPES),
                        Asset.external_qualified_name.is_not(None),
                    )
                    .order_by(Asset.id)
                    .limit(100)
                ).all()
            if not rows:
                break
            after = rows[-1].id
            started = monotonic()
            entities = {
                asset_id: (ENTITY_TYPES[kind], tuple(policy.tag_parts(locator)))
                for asset_id, kind, locator in rows
                if locator is not None
            }
            try:
                bulk = connector.read_bulk_tags(entities)
            except (ConnectorAuthenticationError, ConnectorCancelledError):
                raise
            except ConnectorError:
                # A missing relation, denied query or oversized result gets
                # no deletion authority. Fall back to the exact REST inventory.
                coordination_metric("tag_sql_fallback_batches")
                bulk = None
            snapshots = {} if bulk is None else bulk
            fallback_ids = set(entities) if bulk is None else set()
            if bulk is not None:
                coordination_metric("tag_sql_batches")
                # Information schema applies visibility filters. Confirm any
                # apparent removal in REST before erasing an existing source link.
                with factory() as db:
                    previous: dict[int, set[str]] = defaultdict(set)
                    for asset_id, name in db.execute(
                        select(TagAssignment.entity_id, Tag.name)
                        .join(Tag, Tag.id == TagAssignment.tag_id)
                        .where(
                            TagAssignment.source_system_id == source_id,
                            TagAssignment.entity_id.in_(entities),
                        )
                    ):
                        previous[asset_id].add(name)
                fallback_ids.update(
                    asset_id
                    for asset_id, observed in snapshots.items()
                    if previous[asset_id] - {validate_name(name) for name in observed}
                    or any(value in ("", None) for value in observed.values())
                )
            with state("http"):
                futures = []
                for asset_id in sorted(fallback_ids):
                    snapshots.pop(asset_id, None)
                    # Keep shared request counters, but only the owning thread records wall-clock intervals.
                    worker_context = copy_context()
                    worker_context.run(current_activity.set, None)
                    futures.append(
                        (
                            asset_id,
                            pool.submit(
                                worker_context.run, snapshot, *entities[asset_id]
                            ),
                        )
                    )
                for asset_id, future in futures:
                    result = future.result()
                    if isinstance(result, str):
                        failures[result] += 1
                    else:
                        snapshots[asset_id] = result
            coordination_metric("tag_retrieval_seconds", monotonic() - started)
            coordination_metric("tag_assets_enumerated", len(snapshots))
            coordination_metric(
                "tag_assignments_processed", sum(map(len, snapshots.values()))
            )
            require_owner()
            if snapshots:
                started = monotonic()
                result = retry_unit(context.lease, partial(persist, snapshots))
                for metric, value in asdict(result).items():
                    coordination_metric(f"tag_{metric}", value)
                coordination_metric("tag_persistence_seconds", monotonic() - started)
    if failures:
        coordination_metric("tag_incomplete_assets", sum(failures.values()))
        # Positive evidence from completed scopes is retained. The scan does
        # not publish success or global absence while tag coverage is incomplete.
        reasons = ", ".join(
            f"{reason}: {count}" for reason, count in sorted(failures.items())
        )
        raise SyncFailure(
            "tag_discovery_incomplete",
            f"Unity Catalog tag retrieval incomplete ({reasons})",
        )
