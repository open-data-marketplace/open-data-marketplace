"""Committed Unity Catalog scope outcomes, independent of the bounded technical journal."""

from collections.abc import Iterable
from datetime import UTC, datetime
from json import dumps
from typing import Literal
from urllib.parse import unquote

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.source_systems.access import require_source_operation
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User

ScopeStatus = Literal["processing", "completed", "warning", "failed", "cancelled"]


class ScanScopeProgress(BaseModel):
    # Canonical, source-qualified locators distinguish names containing separators and different catalogs.
    scope_id: str
    catalog_name: str
    schema_name: str | None = None
    status: ScopeStatus = "processing"
    discovered: int = Field(default=0, ge=0)
    created: int = Field(default=0, ge=0)
    updated: int = Field(default=0, ge=0)
    unchanged: int = Field(default=0, ge=0)
    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: float | None = None


class ScanScopeProgressPage(BaseModel):
    # Scope pages replace prior snapshots; clients never add event deltas or replay counts.
    items: list[ScanScopeProgress]
    total: int
    available: bool


class ScopeProgressHead(BaseModel):
    # Streaming only the current scope keeps the event transport independent of catalogue size.
    current_scope: ScanScopeProgress | None = None
    scope_details_available: bool = False
    scope_revision: int = 0


class ScopeProgressJournal(ScopeProgressHead):
    scope_progress: dict[str, ScanScopeProgress] = Field(default_factory=dict)


def scope_activity_suffix(locators: Iterable[str | None]) -> str:
    # Name every represented scope, not just the last Asset, without exposing source settings or unbounded detail.
    scopes = sorted(
        {
            tuple(locator.split("/")[3:5])
            for locator in locators
            if locator is not None and locator.startswith("unity_catalog://")
        }
    )
    labels = [
        ", ".join(
            f"{kind} {dumps(unquote(name), ensure_ascii=False)}"
            for kind, name in zip(("catalog", "schema"), scope, strict=False)
        )
        for scope in scopes[:3]
        if scope
    ]
    if not labels:
        return ""
    if len(scopes) > 3:
        labels.append(f"+{len(scopes) - 3} more scopes")
    detail = "; ".join(labels)
    # The activity contract allows 600 characters; reserve room for the unchanged outcome counters.
    if len(detail) > 300:
        detail = detail[:297] + "..."
    return f" ({detail})"


class ScopeTracker:
    def __init__(self, run: SourceSystemSyncRun):
        # The caller already holds the run's application lock and replay receipt.
        self.run = run
        self.journal = ScopeProgressJournal.model_validate(run.progress_json or {})
        self.stored = self.journal.scope_progress
        self.changed: dict[str, ScanScopeProgress] = {}
        self.current: ScanScopeProgress | None = None
        self.now = datetime.now(UTC)

    def scope(self, locator: str) -> ScanScopeProgress:
        # Read only normalized connector identifiers, never names embedded in human-readable messages.
        parts = locator.split("/")
        scope_id = "/".join(parts[: min(len(parts), 5)])
        if scope_id not in self.changed:
            self.changed[scope_id] = (
                self.stored[scope_id]
                if scope_id in self.stored
                else ScanScopeProgress(
                    scope_id=scope_id,
                    catalog_name=unquote(parts[3]),
                    schema_name=unquote(parts[4]) if len(parts) > 4 else None,
                    started_at=self.now,
                )
            )
        return self.changed[scope_id]

    def asset(self, item: DiscoveredAsset, category: str) -> None:
        # Count exactly where the scanner attributes real, committed Asset outcomes.
        scope = self.scope(item.external_qualified_name)
        scope.discovered += 1
        field = category.removeprefix("assets_")
        setattr(scope, field, getattr(scope, field) + 1)
        self.current = scope

    def complete_scopes(self, batch: DiscoveryBatch) -> None:
        # Enumeration follows its committed Assets; table-level evidence cannot complete an entire schema.
        for enumeration in batch.enumerations:
            if enumeration.container_identity is None:
                continue
            scope = self.scope(enumeration.container_identity)
            depth = len(enumeration.container_identity.split("/"))
            if enumeration.status in {
                "complete",
                "limited",
                "excluded",
                "not_requested",
            }:
                if depth <= 5 and scope.status == "processing":
                    scope.status = "completed"
                    scope.completed_at = datetime.now(UTC)
            else:
                scope.status = "failed" if enumeration.status == "failed" else "warning"
                scope.completed_at = datetime.now(UTC)
            if scope.completed_at:
                scope.duration_ms = (
                    scope.completed_at - scope.started_at
                ).total_seconds() * 1000

    def finish(self, batch: DiscoveryBatch) -> None:
        # Legacy connectors retain their existing JSON history format.
        self.complete_scopes(batch)
        for key, scope in self.changed.items():
            self.stored[key] = scope
        previous = self.run.progress_json or {}
        self.journal.scope_details_available = True
        self.journal.scope_revision += 1
        self.journal.current_scope = (
            self.current
            if self.current and self.current.status == "processing"
            else None
        )
        self.run.progress_json = {
            **previous,
            **self.journal.model_dump(mode="json"),
        }


class CompactScopeTracker(ScopeTracker):
    def __init__(self, db: Session, run: SourceSystemSyncRun, batch: DiscoveryBatch):
        # Resolve only this bounded batch's scopes; no retained run-wide JSON is parsed.
        from app.source_systems.progress_model import ScanScopeDisplay
        from app.unity_catalog.sync.staging_model import StagedDiscovery

        self.db = db
        self.epoch = db.get_one(StagedDiscovery, run.id).epoch
        super().__init__(run)
        locators = [item.external_qualified_name for item in batch.assets]
        locators.extend(
            item.container_identity
            for item in batch.enumerations
            if item.container_identity
        )
        keys = sorted({"/".join(locator.split("/")[:5]) for locator in locators})
        for start in range(0, len(keys), 500):
            self.stored.update(
                {
                    row.scope_id: ScanScopeProgress.model_validate(row.payload)
                    for row in db.scalars(
                        select(ScanScopeDisplay).where(
                            ScanScopeDisplay.run_id == run.id,
                            ScanScopeDisplay.epoch == self.epoch,
                            ScanScopeDisplay.scope_id.in_(keys[start : start + 500]),
                        )
                    )
                }
            )

    def finish(self, batch: DiscoveryBatch) -> None:
        # Display snapshots share the actual effects/checkpoint transaction and cannot inflate replay counters.
        from app.source_systems.progress_model import ScanScopeDisplay

        self.complete_scopes(batch)
        values = [
            dict(
                run_id=self.run.id,
                epoch=self.epoch,
                scope_id=key,
                catalog_folded=scope.catalog_name.casefold(),
                schema_folded=(scope.schema_name or "").casefold(),
                started_at=scope.started_at,
                payload=scope.model_dump(mode="json"),
            )
            for key, scope in self.changed.items()
        ]
        from app.source_systems.telemetry import coordination_metric

        coordination_metric("compact_scope_rows", len(values))
        if values:
            statement = insert(ScanScopeDisplay).values(values)
            self.db.execute(
                statement.on_conflict_do_update(
                    constraint="uq_scan_scope_display",
                    set_={
                        name: getattr(statement.excluded, name)
                        for name in (
                            "catalog_folded",
                            "schema_folded",
                            "started_at",
                            "payload",
                        )
                    },
                )
            )
        head = ScopeProgressHead.model_validate(self.run.progress_json or {})
        head.scope_details_available = True
        head.scope_revision += 1
        head.current_scope = (
            self.current
            if self.current and self.current.status == "processing"
            else None
        )
        self.run.progress_json = {
            **(self.run.progress_json or {}),
            **head.model_dump(mode="json"),
            "scope_projection": {"version": 1, "epoch": self.epoch},
        }


def projected_scopes(
    db: Session,
    run_status: str,
    run_id: int,
    marker: dict,
    *,
    search: str,
    status: ScopeStatus | None,
    changes_only: bool,
    offset: int,
    limit: int,
) -> ScanScopeProgressPage:
    # Preserve the JSON endpoint's exact filters and terminal fallback while reading one bounded display page.
    from app.source_systems.progress_model import ScanScopeDisplay as Display

    if marker.get("version") != 1 or type(marker.get("epoch")) is not int:
        raise HTTPException(409, "Scope display version is unavailable")
    original = Display.payload["status"].as_string()
    fallback = (
        "failed"
        if run_status == "failed"
        else "cancelled"
        if run_status == "cancelled"
        else "warning"
    )
    effective = (
        case((original == "processing", fallback), else_=original)
        if run_status not in {"queued", "running"}
        else original
    )
    filters = [Display.run_id == run_id, Display.epoch == marker["epoch"]]
    if search:
        filters.append(
            or_(
                Display.catalog_folded.contains(search.casefold(), autoescape=True),
                Display.schema_folded.contains(search.casefold(), autoescape=True),
            )
        )
    if status is not None:
        filters.append(effective == status)
    if changes_only:
        filters.append(
            or_(
                Display.payload["created"].as_integer() > 0,
                Display.payload["updated"].as_integer() > 0,
                effective.in_(["warning", "failed"]),
            )
        )
    total = db.scalar(select(func.count()).select_from(Display).where(*filters)) or 0
    items = []
    for payload, resolved in db.execute(
        select(Display.payload, effective)
        .where(*filters)
        .order_by(Display.started_at, Display.scope_id)
        .offset(offset)
        .limit(limit)
    ):
        items.append(ScanScopeProgress.model_validate({**payload, "status": resolved}))
    return ScanScopeProgressPage(items=items, total=total, available=True)


def record_scope_asset(db: Session, item: DiscoveredAsset, category: str) -> None:
    # Other connectors keep their existing progress contract and counters.
    tracker = db.info.get("scan_scope_tracker")
    if isinstance(tracker, ScopeTracker):
        tracker.asset(item, category)


def read_scopes(
    system_id: int,
    run_id: int,
    db: Session,
    user: User,
    *,
    search: str = "",
    status: ScopeStatus | None = None,
    changes_only: bool = False,
    offset: int = 0,
    limit: int = 50,
) -> ScanScopeProgressPage:
    # Match the progress stream's source-first authorization without exposing raw run configuration.
    source = db.get(SourceSystem, system_id)
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_operation(db, user, source)
    row = db.execute(
        select(SourceSystemSyncRun.progress_json, SourceSystemSyncRun.status).where(
            SourceSystemSyncRun.id == run_id,
            SourceSystemSyncRun.source_system_id == system_id,
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Sync run not found")
    log, run_status = row
    marker = (log or {}).get("scope_projection")
    if isinstance(marker, dict):
        return projected_scopes(
            db,
            run_status,
            run_id,
            marker,
            search=search,
            status=status,
            changes_only=changes_only,
            offset=offset,
            limit=limit,
        )
    journal = ScopeProgressJournal.model_validate(log or {})
    items: list[ScanScopeProgress] = []
    needle = search.casefold()
    for scope in journal.scope_progress.values():
        # Terminal run status cannot leave an unfinished scope looking active or imply successful completion.
        if scope.status == "processing" and run_status not in {"queued", "running"}:
            scope.status = (
                "failed"
                if run_status == "failed"
                else "cancelled"
                if run_status == "cancelled"
                else "warning"
            )
        if needle and not any(
            needle in name.casefold()
            for name in (scope.catalog_name, scope.schema_name or "")
        ):
            continue
        if status is not None and scope.status != status:
            continue
        if (
            changes_only
            and scope.created == scope.updated == 0
            and scope.status not in {"warning", "failed"}
        ):
            continue
        items.append(scope)
    # First observation order is stable across snapshots, including transitions to completion.
    items.sort(key=lambda scope: (scope.started_at, scope.scope_id))
    return ScanScopeProgressPage(
        items=items[offset : offset + limit],
        total=len(items),
        available=journal.scope_details_available,
    )
