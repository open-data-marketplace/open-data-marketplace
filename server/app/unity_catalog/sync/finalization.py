"""Accepted-generation, source-fenced finalization; no unit owns the entire source inventory."""

from typing import TYPE_CHECKING
from urllib.parse import quote

from pydantic import JsonValue
from sqlalchemy import Select, exists, false, func, or_, select, text, tuple_, update
from sqlalchemy.orm import Session, selectinload

from app.assets import source_sync_service as sync
from app.assets.model import Asset
from app.connectors.errors import ConnectorDiscoveryError
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import FinalizationProgress, record_activity
from app.source_systems.scan_logging import emit_scan
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.telemetry import measured_phase
from app.unity_catalog.sync.comparison import _decision
from app.unity_catalog.sync.comparison_queries import (
    MISSING,
    MISSING_FRONTIER,
    MISSING_WINDOW,
)
from app.unity_catalog.sync.staging_model import (
    StagedChange,
    StagedConflict,
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedObservation,
    StagedPopulation,
)

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext
    from app.unity_catalog.sync.staging_store import StagingStore

VERSION = 1


def number(state: StagedDiscovery, key: str) -> int:
    # Malformed or future checkpoints must never silently restart effects at zero.
    value = state.finalization.get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConnectorDiscoveryError()
    if key == "batch_size" and not 1 <= value <= 500:
        raise ConnectorDiscoveryError()
    return value


def advance(
    db: Session, context: "RunContext", state: StagedDiscovery, **changes: JsonValue
) -> None:
    # Public progress and durable checkpoints commit together with their actual safe-unit effects.
    previous_phase = state.finalization.get("phase")
    state.finalization = {**state.finalization, **changes}
    progress = FinalizationProgress.model_validate(state.finalization)
    run = db.get_one(SourceSystemSyncRun, context.run_id)
    if record_activity(
        run,
        "reconciling",
        f"Finalization: {progress.phase}; missing transitions {run.assets_marked_missing}.",
        force=previous_phase != progress.phase or progress.required_complete,
    ):
        run.progress_json = {
            **(run.progress_json or {}),
            "finalization": progress.model_dump(mode="json"),
        }


def receipt(
    db: Session,
    state: StagedDiscovery,
    stage: str,
    key: str,
    payload: dict[str, JsonValue],
    *,
    done: bool = True,
) -> None:
    # The source fence serializes receipt creation; a unique key is the final replay guard.
    db.add(
        StagedFinalizationReceipt(
            run_id=state.run_id,
            epoch=state.epoch,
            stage=stage,
            key=key,
            payload=payload,
            done=done,
        )
    )


def initialize(store: "StagingStore", complete: bool, warning: bool) -> None:
    # Enumeration, validation and all application cursors must be committed before absence gains authority.
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id, with_for_update=True)
        if state.finalization:
            if (
                type(state.finalization.get("version")) is not int
                or state.finalization.get("version") != VERSION
                or number(state, "epoch") != state.epoch
            ):
                raise ConnectorDiscoveryError()
            return
        if state.phase != "application":
            raise ConnectorDiscoveryError()
        # A qualified ordered summary already checked every claim, including held descendants and duplicate versions.
        from app.unity_catalog.sync.comparison_units import Summary, load

        summary = (
            load(db, state, "completion", Summary)
            if state.comparison.get("mode") != "off"
            else None
        )
        if summary is not None and summary.done:
            maximum = summary.replay_max_id
        else:
            # Comparison-off remains conservative: probe only the unapplied suffix using the replay index.
            maximum = (
                db.scalar(
                    select(StagedObservation.id)
                    .join(
                        StagedDiscovery,
                        StagedDiscovery.run_id == StagedObservation.run_id,
                    )
                    .where(
                        StagedObservation.run_id == run.id,
                        StagedObservation.epoch == state.epoch,
                        StagedObservation.id > state.observation_cursor,
                        ~store.held(StagedObservation.locator),
                    )
                    .order_by(StagedObservation.id)
                    .limit(1)
                )
                or 0
            )
        populations = (
            db.scalar(
                select(func.max(StagedPopulation.id)).where(
                    StagedPopulation.run_id == run.id,
                    StagedPopulation.epoch == state.epoch,
                )
            )
            or 0
        )
        applied_proof = None
        if state.comparison and state.comparison.get("mode") != "off":
            from app.unity_catalog.sync.readiness import require

            applied_proof = require(db, state, run, "applied")
        if state.observation_cursor < maximum or state.enumeration_cursor < populations:
            raise ConnectorDiscoveryError()
        advance(
            db,
            store.context,
            state,
            version=VERSION,
            epoch=state.epoch,
            batch_size=store.settings.finalization_batch_size,
            phase="missing",
            complete=complete,
            warning=warning,
            enumerated=True,
            identity_validated=True,
            applied=True,
            # The qualified proof already counted withheld claims; an empty-set probe must not rescan fresh input.
            has_withheld=applied_proof.withheld > 0
            if applied_proof is not None
            else bool(
                db.scalar(
                    select(
                        exists(
                            select(StagedChange.id).where(
                                StagedChange.run_id == run.id,
                                StagedChange.epoch == state.epoch,
                                StagedChange.category == "withheld",
                            )
                        )
                    )
                )
            ),
            reconciled=False,
            coverage_completed=False,
            lineage_pending=True,
            compatibility_pending=True,
            required_complete=False,
        )
    # The initialized checkpoint is durable, so resumed finalization does not emit another start.
    emit_scan(
        "scan.finalization_started", phase="metadata_finalization", status="running"
    )


@measured_phase("reconciliation")
def missing_unit(store: "StagingStore") -> bool:
    # Recompute absence against accepted observations after moves and all positive application have committed.
    from app.assets.history_service import finalize_history_unit

    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        db.info["asset_history_provenance"] = {
            "stage": "missing",
            "epoch": state.epoch,
            "cursor": number(state, "missing_cursor"),
        }
        if state.finalization.get("phase") != "missing":
            return False
        if store.context.job_kind == "discovery":
            advance(db, store.context, state, phase="coverage", reconciled=True)
            return False
        # Reconciliation shares the provisional source frontier; newly created application rows cannot become absence candidates.
        if "missing_upper" not in state.finalization:
            provisional = state.comparison.get("missing")
            upper = provisional.get("upper") if isinstance(provisional, dict) else None
            if not isinstance(upper, int):
                upper = (
                    db.scalar(
                        text(MISSING_FRONTIER), {"source": store.context.source_id}
                    )
                    or 0
                )
            state.finalization = {**state.finalization, "missing_upper": upper}
        window = db.scalars(
            text(MISSING_WINDOW),
            {
                "source": store.context.source_id,
                "cursor": number(state, "missing_cursor"),
                "upper": number(state, "missing_upper"),
                "limit": number(state, "batch_size"),
            },
        ).all()
        if not window:
            advance(db, store.context, state, phase="coverage", reconciled=True)
            return False
        rows = (
            db.execute(
                text(MISSING),
                {
                    "run": run.id,
                    "epoch": state.epoch,
                    "source": store.context.source_id,
                    "cursor": number(state, "missing_cursor"),
                    "window_end": window[-1],
                    "limit": number(state, "batch_size"),
                    "started": store.context.started_at,
                    "all_catalogs": store.context.scope.catalogs is None,
                    "catalogs": [
                        quote(n, safe="") for n in store.context.scope.catalogs or ()
                    ],
                    "all_schemas": store.context.scope.schemas is None,
                    "schemas": [
                        quote(n, safe="") for n in store.context.scope.schemas or ()
                    ],
                },
            )
            .mappings()
            .all()
        )
        if not rows:
            # A checked window of matches is durable progress, never proof that later IDs are absent or complete.
            receipt(
                db,
                state,
                "missing",
                str(window[-1]),
                {"asset_ids": [], "transitions": 0},
            )
            advance(db, store.context, state, missing_cursor=window[-1])
            return True
        ids = [r["id"] for r in rows]
        assets = list(
            db.scalars(
                select(Asset)
                .where(
                    Asset.id.in_(ids), Asset.source_system_id == store.context.source_id
                )
                .order_by(Asset.id)
                .with_for_update(of=Asset)
                .options(selectinload(Asset.asset_type))
                .execution_options(include_excluded_assets=True, populate_existing=True)
            )
        )
        selected = []
        for asset in assets:
            # A steward or authority change since provisional comparison is a live veto, never implicit ownership transfer.
            name = asset.external_qualified_name or ""
            try:
                root = store.context.policy.scope_root(name)
            except ConnectorDiscoveryError:
                continue
            if (
                asset.origin != "discovered"
                or asset.status not in {"active", "deprecated"}
                or not asset.scan_eligible
                or asset.last_seen_at is not None
                and asset.last_seen_at >= store.context.started_at
            ):
                continue
            if (
                store.context.policy.includes_missing(
                    asset.asset_type.code,
                    name,
                    (asset.metadata_json or {}).get("_source_sync") or {},
                    {root},
                )
                and _decision(store, name, asset.asset_type.code).eligible
            ):
                selected.append(asset)
        from app.source_systems.model import SourceSystem
        from app.source_systems.scope_history import ScopeHistoryBatch

        ScopeHistoryBatch(
            db,
            run,
            db.get_one(SourceSystem, store.context.source_id),
            store.context.namespace_kinds,
        ).missing(selected)
        changed = sync.mark_assets_missing(db, selected)
        run.assets_marked_missing += changed
        if selected:
            db.execute(
                update(DiscoveredContainer)
                .where(
                    DiscoveredContainer.source_system_id == store.context.source_id,
                    DiscoveredContainer.imported_asset_id.in_([a.id for a in selected]),
                )
                .values(
                    enumeration_complete=False,
                    diagnostics={"state": "missing", "run_id": run.id},
                )
            )
        receipt(
            db,
            state,
            "missing",
            str(window[-1]),
            {"asset_ids": [a.id for a in selected], "transitions": changed},
        )
        advance(db, store.context, state, missing_cursor=window[-1])
        finalize_history_unit(db)
        return True


def _blocked_coverage_statement(
    identifiers: list[int], run_id: int, epoch: int, has_withheld: bool
) -> Select[int]:
    # Each bounded coverage unit reads blocking evidence once; stale run statistics cannot cause a retained-table probe per container.
    conflicts = (
        select(StagedConflict.locator)
        .where(StagedConflict.run_id == run_id, StagedConflict.epoch == epoch)
        .cte("coverage_conflicts")
        .prefix_with("MATERIALIZED")
    )
    changes = (
        select(StagedChange.locator)
        .where(
            StagedChange.run_id == run_id,
            StagedChange.epoch == epoch,
            # The applied barrier already proved every positive claim. Only immutable withheld keys can block coverage now.
            text("source_staged_change.category='withheld'"),
        )
        .cte("coverage_unapplied_changes")
        .prefix_with("MATERIALIZED")
    )
    name = DiscoveredContainer.qualified_name.collate("C")
    conflict_name, change_name = conflicts.c.locator, changes.c.locator
    # The same exact ancestor/descendant tests protect withheld identities and incomplete column populations.
    return select(DiscoveredContainer.id).where(
        DiscoveredContainer.id.in_(identifiers),
        or_(
            exists(
                select(conflict_name).where(
                    or_(
                        conflict_name.is_(None),
                        conflict_name == name,
                        func.left(name, func.length(conflict_name) + 1)
                        == conflict_name + "/",
                        func.left(conflict_name, func.length(name) + 1) == name + "/",
                    )
                )
            ),
            exists(
                select(change_name).where(
                    or_(
                        change_name == name,
                        (change_name >= name + "/") & (change_name < name + "0"),
                    )
                )
            )
            if has_withheld
            else false(),
        ),
    )


@measured_phase("coverage")
def coverage_unit(store: "StagingStore") -> bool:
    # Bounded current-generation flags remain provisional until all required downstream work completes.
    from app.source_systems.scan_coverage import record_container_coverage
    from app.unity_catalog.sync.enumeration_evidence import for_locators

    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        if state.finalization.get("phase") != "coverage":
            return False
        kind = state.finalization.get("coverage_kind", "")
        if not isinstance(kind, str) or kind not in {
            "",
            "catalog",
            "schema",
            "table",
            "view",
        }:
            raise ConnectorDiscoveryError()
        identifiers = list(
            db.scalars(
                select(DiscoveredContainer.id)
                .where(
                    DiscoveredContainer.source_system_id == store.context.source_id,
                    text(
                        "source_discovered_container.kind::text IN ('catalog','schema','table','view')"
                    ),
                    tuple_(DiscoveredContainer.kind, DiscoveredContainer.id)
                    > (
                        kind,
                        number(state, "coverage_cursor"),
                    ),
                )
                .order_by(DiscoveredContainer.kind, DiscoveredContainer.id)
                .limit(number(state, "batch_size"))
            )
        )
        # Resolve covered cursor IDs first, then lock only those bounded rows; generic plans can stay index-only.
        rows = list(
            db.scalars(
                select(DiscoveredContainer)
                .where(
                    DiscoveredContainer.id.in_(identifiers),
                )
                .order_by(DiscoveredContainer.kind, DiscoveredContainer.id)
                .with_for_update()
            )
        )
        if not rows:
            advance(db, store.context, state, phase="lineage", coverage_completed=True)
            return False
        # Keep imported targets strongly referenced through flush so the ownership listener uses one bounded preload.
        targets = list(
            db.scalars(
                select(Asset)
                .where(
                    Asset.id.in_(
                        [
                            row.imported_asset_id
                            for row in rows
                            if row.imported_asset_id is not None
                        ]
                    )
                )
                .execution_options(include_excluded_assets=True)
            )
        )
        # A complete provider listing cannot certify columns withheld by the identity barrier or unfinished application.
        blocked = set(
            db.scalars(
                _blocked_coverage_statement(
                    [row.id for row in rows],
                    run.id,
                    state.epoch,
                    state.finalization.get("has_withheld", True) is not False,
                )
            )
        )
        enumerations = for_locators(db, run, (row.qualified_name for row in rows))
        for row in rows:
            record_container_coverage(
                db,
                store.context,
                row,
                enumerations,
                bool(state.finalization.get("complete")),
                bool(state.finalization.get("warning")),
            )
            if (
                row.kind in {"table", "view"}
                and row.discovery_run_id == run.id
                and (not store.context.scope.include_relationships or row.id in blocked)
            ):
                row.enumeration_complete = False
        db.flush()
        # The imported targets remain retained until all inventory validators have run.
        del targets
        receipt(db, state, "coverage", str(rows[-1].id), {"containers": len(rows)})
        advance(
            db,
            store.context,
            state,
            coverage_cursor=rows[-1].id,
            coverage_kind=rows[-1].kind,
        )
        return True


@measured_phase("finalization")
def prepare_metadata(
    store: "StagingStore", roots: set[str], complete: bool, warning: bool
) -> None:
    # No worker waits for child jobs; each committed unit is independently reclaimable by the existing queue.
    from app.unity_catalog.sync.readiness import ensure

    ensure(store, "applied")
    initialize(store, complete, warning)
    while store.unit(lambda: missing_unit(store)):
        pass
    while store.unit(lambda: coverage_unit(store)):
        pass


def compatibility_selection_unit(store: "StagingStore") -> bool:
    # Select current relevant releases in bounded pages without locking unrelated Products or releases.
    from app.data_products.compatibility_service import _references_source
    from app.data_products.model import DataProduct, DataProductRelease

    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        if state.finalization.get("compatibility_selected"):
            return False
        rows = (
            db.execute(
                select(
                    DataProduct.id,
                    DataProductRelease.id,
                    DataProductRelease.schema_snapshot,
                )
                .join(
                    DataProductRelease,
                    (DataProductRelease.data_product_id == DataProduct.id)
                    & (
                        DataProductRelease.version
                        == DataProduct.current_published_version
                    ),
                )
                .where(DataProduct.id > number(state, "product_cursor"))
                .order_by(DataProduct.id)
                .limit(number(state, "batch_size"))
            ).all()
            if run.job_kind == "sync"
            else []
        )
        if not rows:
            advance(db, store.context, state, compatibility_selected=True)
            return False
        for product_id, release_id, snapshot in rows:
            if _references_source(snapshot, run.source_system_id, db):
                receipt(
                    db,
                    state,
                    "compatibility",
                    str(product_id),
                    {"product_id": product_id, "selected_release_id": release_id},
                    done=False,
                )
        advance(db, store.context, state, product_cursor=rows[-1][0])
        return True


@measured_phase("compatibility")
def compatibility_unit(store: "StagingStore") -> bool:
    # One Product/release is the semantic unit; current release identity is reread under its established locks.
    from app.data_products.compatibility_service import assess_product
    from app.source_systems.sync_service import _enumerations
    from app.unity_catalog.sync.enumeration_evidence import compact

    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        identifier = db.scalar(
            select(StagedFinalizationReceipt.id)
            .where(
                StagedFinalizationReceipt.run_id == run.id,
                StagedFinalizationReceipt.epoch == state.epoch,
                StagedFinalizationReceipt.stage == "compatibility",
                StagedFinalizationReceipt.done.is_(False),
            )
            .order_by(StagedFinalizationReceipt.id)
            .limit(1)
        )
        # Source serialization protects the pending selection; the exact receipt is locked before its effects.
        work = (
            db.get(StagedFinalizationReceipt, identifier, with_for_update=True)
            if identifier is not None
            else None
        )
        if work is None:
            advance(
                db, store.context, state, phase="terminal", compatibility_pending=False
            )
            return False
        identifier = work.payload.get("product_id")
        if not isinstance(identifier, int):
            raise ConnectorDiscoveryError()
        assessed = assess_product(
            run, db, [] if compact(run) else _enumerations(run), identifier
        )
        work.payload = {**work.payload, "assessed_release_id": assessed}
        work.done = True
        advance(
            db,
            store.context,
            state,
            compatibility_completed=number(state, "compatibility_completed") + 1,
        )
        return True


@measured_phase("finalization")
def prepare_compatibility(store: "StagingStore") -> None:
    # A durable lineage outcome may be unsuccessful, but required outcome accounting cannot be skipped.
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        if not state.lineage_done or not state.finalization.get("coverage_completed"):
            raise ConnectorDiscoveryError()
        advance(db, store.context, state, phase="compatibility", lineage_pending=False)
    while store.unit(lambda: compatibility_selection_unit(store)):
        pass
    while store.unit(lambda: compatibility_unit(store)):
        pass
    from app.unity_catalog.sync.readiness import ensure

    ensure(store, "missing")


def require_terminal(db: Session, context: "RunContext") -> None:
    # Parent success and external-application readiness can only commit after every required durable unit.
    state = db.get_one(StagedDiscovery, context.run_id, with_for_update=True)
    pending = db.scalar(
        select(StagedFinalizationReceipt.id)
        .where(
            StagedFinalizationReceipt.run_id == context.run_id,
            StagedFinalizationReceipt.epoch == state.epoch,
            StagedFinalizationReceipt.done.is_(False),
        )
        .limit(1)
    )
    if (
        state.finalization.get("phase") != "terminal"
        or not state.lineage_done
        or not state.finalization.get("reconciled")
        or not state.finalization.get("coverage_completed")
        or state.finalization.get("compatibility_pending") is not False
        or pending is not None
    ):
        raise ConnectorDiscoveryError()
