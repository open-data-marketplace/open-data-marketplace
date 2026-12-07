"""Transactional namespace receipts; no provider payloads or individual Asset journals."""

from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import case, func, literal, select, update
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.source_systems.execution_lease import database_now
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_diagnostics import VISIBILITY_LIMITS, safe_code
from app.source_systems.scan_history_model import ScanScopeHistory
from app.source_systems.scan_schemas import NamespaceKind
from app.source_systems.scan_service import chain_for_name


class ScopeDiscoverySummary(BaseModel):
    # Page receipts retain bounded counts, including reads committed before Asset application begins.
    epoch: int
    abandoned: bool = False
    received_by_type: dict[str, int] = Field(default_factory=dict)
    population_counts: dict[str, int] = Field(default_factory=dict)
    diagnostics: dict[str, int] = Field(default_factory=dict)


class ScopeHistoryBatch:
    def __init__(
        self,
        db: Session,
        run: SourceSystemSyncRun,
        source: SourceSystem,
        namespace_kinds: tuple[NamespaceKind, ...] | None,
    ) -> None:
        # Source/run fencing belongs to the caller; this writer never commits independently.
        self.db = db
        self.run = run
        self.source = source
        self.namespace_kinds = namespace_kinds
        self.now = database_now(db)
        self.rows: dict[str, ScanScopeHistory] = {}
        self.saved: set[str] = set()

    def scope(self, name: str, kind: str | None = None) -> ScanScopeHistory | None:
        # Reuse connector-aware namespace decoding, including percent-encoded separators.
        chain = chain_for_name(
            self.source, name, kind, container_kinds=self.namespace_kinds
        )
        selected = None
        for container in chain:
            if container.kind == "table":
                continue
            key = container.canonical_identity
            if key not in self.rows:
                row = self.db.scalar(
                    select(ScanScopeHistory).where(
                        ScanScopeHistory.run_id == self.run.id,
                        ScanScopeHistory.scope_id == key,
                    )
                )
                if row is None:
                    row = ScanScopeHistory(
                        run_id=self.run.id,
                        scope_id=key,
                        parent_scope_id=container.parent_identity,
                        kind=container.kind,
                        name=container.name,
                        status="processing",
                        started_at=self.now,
                        observed=0,
                        created=0,
                        updated=0,
                        unchanged=0,
                        excluded=0,
                        missing_detection="not_assessed",
                        listed_by_type={},
                        enumeration_counts={},
                        diagnostics={},
                        milestones={"first_recorded": self.now.isoformat()},
                        discovery={},
                    )
                    self.db.add(row)
                self.rows[key] = row
            selected = self.rows[key]
        return selected

    def discovery_page(
        self,
        assets: list[DiscoveredAsset],
        *,
        locator: str | None,
        epoch: int,
        status: str,
        diagnostic: str | None,
    ) -> None:
        # Called only after the staging page's replay guard, in the same fenced transaction.
        summaries: dict[str, ScopeDiscoverySummary] = {}

        def summary(row: ScanScopeHistory) -> ScopeDiscoverySummary:
            # Restarted discovery replaces abandoned epoch counts, never previously committed Asset outcomes.
            if row.scope_id not in summaries:
                previous = (
                    ScopeDiscoverySummary.model_validate(row.discovery)
                    if row.discovery
                    else None
                )
                summaries[row.scope_id] = (
                    previous
                    if previous is not None and previous.epoch == epoch
                    else ScopeDiscoverySummary(epoch=epoch)
                )
                if row.missing_reason == "discovery_epoch_abandoned":
                    row.status = "processing"
                    row.missing_reason = None
                    row.missing_detection = "not_assessed"
            return summaries[row.scope_id]

        for item in assets:
            row = self.scope(item.external_qualified_name, item.asset_type_code)
            if row is not None:
                counts = summary(row).received_by_type
                counts[item.asset_type_code] = counts.get(item.asset_type_code, 0) + 1
        if locator:
            row = self.scope(locator)
            if row is not None:
                value = summary(row)
                if status != "pending":
                    value.population_counts[status] = (
                        value.population_counts.get(status, 0) + 1
                    )
                if diagnostic:
                    code = safe_code(diagnostic)
                    value.diagnostics[code] = value.diagnostics.get(code, 0) + 1
        for key, value in summaries.items():
            row = self.rows[key]
            row.discovery = value.model_dump(mode="json")
            row.milestones = {
                **row.milestones,
                "discovery_last_received": self.now.isoformat(),
            }

    def listed(self, item: DiscoveredAsset, *, eligible: bool) -> None:
        # Listed objects include policy exclusions; applied outcomes are counted separately.
        row = self.scope(item.external_qualified_name, item.asset_type_code)
        if row is None:
            return
        row.listed_by_type = {
            **row.listed_by_type,
            item.asset_type_code: row.listed_by_type.get(item.asset_type_code, 0) + 1,
        }
        row.excluded += not eligible
        if not eligible and item.external_qualified_name == row.scope_id:
            row.status = "skipped"
        if not eligible:
            row.diagnostics = {
                **row.diagnostics,
                "policy_excluded": row.diagnostics.get("policy_excluded", 0) + 1,
            }
        row.milestones = {
            **row.milestones,
            "metadata_received": self.now.isoformat(),
        }

    def applied(self, item: DiscoveredAsset, category: str) -> None:
        # Called at the same point that real Asset outcomes contribute to the run totals.
        row = self.scope(item.external_qualified_name, item.asset_type_code)
        if row is None:
            return
        row.observed += 1
        if row.status in {"skipped", "completed"}:
            row.status = "processing"
            row.completed_at = None
        field = category.removeprefix("assets_")
        if field not in {"created", "updated", "unchanged"}:
            raise ValueError("Unsupported scan outcome")
        setattr(row, field, getattr(row, field) + 1)
        self.saved.add(row.scope_id)
        row.milestones = {
            **row.milestones,
            "last_saved": self.now.isoformat(),
        }

    def enumerated(self, batch: DiscoveryBatch) -> None:
        # Aggregate nested populations without retaining any Table/Column names.
        self.now = database_now(self.db)
        for key in self.saved:
            row = self.rows[key]
            row.milestones = {
                **row.milestones,
                "last_saved": self.now.isoformat(),
            }
        for item in batch.enumerations:
            if item.container_identity is None:
                continue
            row = self.scope(item.container_identity)
            if row is None:
                continue
            row.enumeration_counts = {
                **row.enumeration_counts,
                item.status: row.enumeration_counts.get(item.status, 0) + 1,
            }
            if item.diagnostic:
                code = safe_code(item.diagnostic)
                row.diagnostics = {
                    **row.diagnostics,
                    code: row.diagnostics.get(code, 0) + 1,
                }
            if item.status in {"failed", "forbidden", "unavailable"}:
                row.status = "failed"
            elif item.status == "cancelled" and row.status != "failed":
                row.status = "cancelled"
            elif (
                item.status in {"incomplete", "limited"}
                and item.diagnostic not in VISIBILITY_LIMITS
                and row.status not in {"failed", "cancelled"}
            ):
                row.status = "warning"
            elif row.status not in {"failed", "cancelled", "warning"}:
                # Only a namespace's own enumeration may complete it, not one Table's columns.
                if item.container_identity == row.scope_id:
                    row.status = (
                        "skipped"
                        if item.status in {"excluded", "not_requested"}
                        else "completed"
                    )
            row.milestones = {
                **row.milestones,
                "last_enumerated": self.now.isoformat(),
            }
            if row.status in {"completed", "skipped", "failed", "cancelled"}:
                row.completed_at = self.now

    def missing(self, assets: list[Asset]) -> None:
        # Invoke before the lifecycle transition; count only Assets the shared writer can change.
        for asset in assets:
            if asset.origin != "discovered" or asset.status not in {
                "active",
                "deprecated",
            }:
                continue
            row = self.scope(asset.external_qualified_name or "", asset.asset_type.code)
            if row is not None:
                row.marked_missing = (row.marked_missing or 0) + 1
                row.missing_detection = "partial"
                row.milestones = {
                    **row.milestones,
                    "missing_recorded": self.now.isoformat(),
                }


def record_applied(db: Session, item: DiscoveredAsset, category: str) -> None:
    # A transaction-local collector keeps bulk and ordinary Asset application on one path.
    collector = db.info.get("scope_history")
    if isinstance(collector, ScopeHistoryBatch):
        collector.applied(item, category)


def finish_scope_history(db: Session, run: SourceSystemSyncRun) -> None:
    # One bounded SQL statement closes receipts even after cancellation, failure or worker recovery.
    if run.status in {"queued", "running"} or run.id is None:
        return
    table = ScanScopeHistory
    now: datetime = run.completed_at or database_now(db)
    successful = run.status in {"succeeded", "partially_succeeded"}
    assessed = run.job_kind == "sync" and run.inventory_complete is True
    status = case(
        (table.status.in_(("failed", "cancelled", "warning", "skipped")), table.status),
        (table.status == "completed", table.status),
        else_="completed"
        if run.status == "succeeded"
        else "warning"
        if successful
        else "cancelled"
        if run.status == "cancelled"
        else "failed",
    )
    eligible = table.status.not_in(("skipped", "failed", "cancelled", "warning")) & (
        table.excluded == 0
    )
    # A zero is known only after complete reconciliation; unknown/withheld scopes stay NULL.
    db.execute(
        update(table)
        .where(table.run_id == run.id, table.finished_at.is_(None))
        .values(
            status=status,
            completed_at=func.coalesce(table.completed_at, now),
            finished_at=now,
            marked_missing=case(
                (eligible & assessed, func.coalesce(table.marked_missing, 0)),
                else_=table.marked_missing,
            ),
            missing_detection=case(
                (literal(run.job_kind != "sync"), "not_requested"),
                (eligible & assessed, "performed"),
                (table.marked_missing.is_not(None), "partial"),
                else_="withheld",
            ),
            missing_reason=case(
                (literal(run.job_kind != "sync"), "metadata_not_requested"),
                (eligible & assessed, None),
                (
                    table.status == "skipped",
                    func.coalesce(table.missing_reason, "scope_excluded"),
                ),
                (table.excluded > 0, "scope_contains_exclusions"),
                else_="incomplete_or_limited_coverage"
                if successful
                else "scan_interrupted",
            ),
            milestones=table.milestones.op("||")({"finished": now.isoformat()}),
        )
        .execution_options(synchronize_session=False)
    )


def abandon_discovery_history(db: Session, run_id: int, epoch: int) -> None:
    # Keep names read in an abandoned epoch visible without treating them as accepted scope coverage.
    table = ScanScopeHistory
    db.execute(
        update(table)
        .where(
            table.run_id == run_id,
            table.discovery["epoch"].as_integer() == epoch,
            table.finished_at.is_(None),
        )
        .values(
            discovery=table.discovery.op("||")({"abandoned": True}),
            status="skipped",
            missing_detection="withheld",
            missing_reason="discovery_epoch_abandoned",
        )
        .execution_options(synchronize_session=False)
    )
