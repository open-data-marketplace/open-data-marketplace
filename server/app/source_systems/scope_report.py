"""Read retained scope evidence and legacy projections without changing scan outcomes."""

import csv
import io
from collections.abc import Iterator

from sqlalchemy import (
    DateTime,
    String,
    case,
    cast,
    column,
    func,
    literal,
    select,
    union_all,
)
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from app.core.database.types import JSON
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress_model import ScanScopeDisplay
from app.source_systems.scan_history_model import ScanScopeHistory
from app.source_systems.scan_history_service import read
from app.source_systems.scope_report_schemas import (
    ScanScopeCounts,
    ScanScopeMilestone,
    ScanScopeReportItem,
    ScanScopeReportPage,
    ScopeReportSort,
    ScopeReportStatus,
)
from app.users.model import User

COUNT_FIELDS = ("observed", "created", "updated", "unchanged", "marked_missing")
STATUS_PRIORITY: tuple[ScopeReportStatus, ...] = (
    "failed",
    "cancelled",
    "warning",
    "processing",
    "completed",
    "skipped",
    "unknown",
)
PHASES = {
    "first_recorded": "First scope evidence recorded",
    "discovery_last_received": "Last discovery page recorded",
    "metadata_received": "Metadata received for application",
    "last_saved": "Committed metadata saved",
    "last_enumerated": "Enumeration evidence recorded",
    "missing_recorded": "Missing-state transitions committed",
    "finished": "Scope receipt finalized",
}


def _nodes(db: Session, run: SourceSystemSyncRun) -> CTE:
    # The retained receipt is authoritative; legacy data is read only when no receipt exists.
    history = ScanScopeHistory
    if db.scalar(select(history.id).where(history.run_id == run.id).limit(1)):
        return (
            select(
                history.scope_id,
                history.parent_scope_id,
                history.kind,
                history.name,
                history.status,
                history.started_at,
                history.completed_at,
                *(getattr(history, key) for key in COUNT_FIELDS),
                history.missing_detection,
                history.missing_reason,
                history.milestones,
                history.discovery,
                history.diagnostics,
                literal("retained").label("origin"),
            )
            .where(history.run_id == run.id)
            .cte("scope_nodes")
        )
    marker = (run.progress_json or {}).get("scope_projection")
    if isinstance(marker, dict) and marker.get("version") == 1:
        payloads = (
            select(ScanScopeDisplay.payload.label("payload"))
            .where(
                ScanScopeDisplay.run_id == run.id,
                ScanScopeDisplay.epoch == marker.get("epoch"),
            )
            .cte("legacy_payloads")
        )
    else:
        # PostgreSQL pages historical JSON scopes without returning an unbounded document to the client.
        values = func.jsonb_each(
            literal((run.progress_json or {}).get("scope_progress", {}), type_=JSON)
        ).table_valued(column("key", String), column("value", JSON))
        payloads = select(values.c.value.label("payload")).cte("legacy_payloads")
    p = payloads.c.payload
    identity = p["scope_id"].as_string()
    schema = p["schema_name"].as_string()
    parent = func.regexp_replace(identity, "/[^/]+$", "")
    raw_status = p["status"].as_string()
    terminal = (
        "failed"
        if run.status == "failed"
        else "cancelled"
        if run.status == "cancelled"
        else "warning"
    )
    legacy = select(
        identity.label("scope_id"),
        case((schema.is_not(None), parent), else_=None).label("parent_scope_id"),
        case((schema.is_not(None), "schema"), else_="catalog").label("kind"),
        func.coalesce(schema, p["catalog_name"].as_string()).label("name"),
        case(
            (
                raw_status == "processing",
                raw_status
                if run.status in {"queued", "running"}
                else literal(terminal),
            ),
            else_=raw_status,
        ).label("status"),
        cast(p["started_at"].as_string(), DateTime(timezone=True)).label("started_at"),
        cast(p["completed_at"].as_string(), DateTime(timezone=True)).label(
            "completed_at"
        ),
        *(
            p["discovered" if key == "observed" else key].as_integer().label(key)
            for key in COUNT_FIELDS[:-1]
        ),
        cast(literal(None), history.marked_missing.type).label("marked_missing"),
        literal("not_assessed").label("missing_detection"),
        literal("historical_evidence_unavailable").label("missing_reason"),
        literal({}, type_=JSON).label("milestones"),
        literal({}, type_=JSON).label("discovery"),
        literal({}, type_=JSON).label("diagnostics"),
        literal("legacy").label("origin"),
        p["catalog_name"].as_string().label("catalog_name"),
    ).cte("legacy_scopes")
    existing = legacy.alias("existing_parent")
    # Some old journals recorded only schemas. A context-only parent is not a fabricated scan record.
    parents = (
        select(
            legacy.c.parent_scope_id.label("scope_id"),
            cast(literal(None), String).label("parent_scope_id"),
            literal("catalog").label("kind"),
            legacy.c.catalog_name.label("name"),
            literal("unknown").label("status"),
            cast(literal(None), DateTime(timezone=True)).label("started_at"),
            cast(literal(None), DateTime(timezone=True)).label("completed_at"),
            *(
                cast(literal(None), history.observed.type).label(key)
                for key in COUNT_FIELDS
            ),
            literal("not_assessed").label("missing_detection"),
            literal("historical_evidence_unavailable").label("missing_reason"),
            literal({}, type_=JSON).label("milestones"),
            literal({}, type_=JSON).label("discovery"),
            literal({}, type_=JSON).label("diagnostics"),
            literal("context").label("origin"),
        )
        .where(
            legacy.c.parent_scope_id.is_not(None),
            ~select(existing.c.scope_id)
            .where(existing.c.scope_id == legacy.c.parent_scope_id)
            .exists(),
        )
        .distinct()
    )
    return union_all(
        select(*(column for column in legacy.c if column.key != "catalog_name")),
        parents,
    ).cte("scope_nodes")


class ScopeReport:
    def __init__(
        self,
        db: Session,
        source_id: int,
        operation_id: int,
        actor: User,
        *,
        search: str = "",
        status: ScopeReportStatus | None = None,
        changes_only: bool = False,
        sort: ScopeReportSort = "started",
    ) -> None:
        # Existing operation authorization binds every query/export to both Source and operation.
        operation = read(db, source_id, actor, operation_id)
        self.db = db
        self.run = (
            db.get(SourceSystemSyncRun, operation.run_id)
            if operation.run_id is not None
            and operation.operation == "metadata_scan"
            and operation.connector_type != "databricks_sql_warehouse"
            else None
        )
        self.nodes = _nodes(db, self.run) if self.run is not None else None
        self.sort = sort
        if self.nodes is None:
            return
        n = self.nodes
        # Recursive ancestor pairs support each connector's recorded hierarchy, not name-based grouping.
        links = select(
            n.c.scope_id.label("descendant"), n.c.scope_id.label("ancestor")
        ).cte("scope_ancestors", recursive=True)
        self.links = links.union(
            select(links.c.descendant, n.c.parent_scope_id)
            .join(n, n.c.scope_id == links.c.ancestor)
            .where(n.c.parent_scope_id.is_not(None))
        )
        ancestor = n.alias("search_ancestor")
        name_match = (
            select(self.links.c.descendant)
            .join(ancestor, ancestor.c.scope_id == self.links.c.ancestor)
            .where(
                self.links.c.descendant == n.c.scope_id,
                ancestor.c.name.collate("C").icontains(search.strip(), autoescape=True),
            )
            .exists()
        )
        conditions = []
        if search.strip():
            conditions.append(name_match)
        if status:
            conditions.append(n.c.status == status)
        if changes_only:
            conditions.append(
                func.coalesce(n.c.created, 0)
                + func.coalesce(n.c.updated, 0)
                + func.coalesce(n.c.marked_missing, 0)
                > 0
            )
        self.matches = select(n.c.scope_id).where(*conditions).cte("matching_scopes")

    def _order(self):
        # Stable ties preserve first-recorded order without implying serial execution.
        assert self.nodes is not None
        n = self.nodes
        return (
            n.c.name
            if self.sort == "name"
            else n.c.status
            if self.sort == "status"
            else n.c.started_at.asc().nulls_last(),
            n.c.scope_id,
        )

    def page(
        self, *, parent_scope_id: str | None = None, offset: int = 0, limit: int = 25
    ) -> ScanScopeReportPage:
        # A parent is context for matching descendants; rollups always cover its complete retained subtree.
        if self.nodes is None:
            return ScanScopeReportPage(
                items=[], total=0, available=False, status_options=[]
            )
        n = self.nodes
        belongs = (
            select(self.links.c.ancestor)
            .where(
                self.links.c.ancestor == n.c.scope_id,
                self.links.c.descendant.in_(select(self.matches.c.scope_id)),
            )
            .exists()
        )
        siblings = select(n).where(
            n.c.parent_scope_id == parent_scope_id
            if parent_scope_id is not None
            else n.c.parent_scope_id.is_(None),
            belongs,
        )
        total = (
            self.db.scalar(select(func.count()).select_from(siblings.subquery())) or 0
        )
        rows = (
            self.db.execute(
                siblings.order_by(*self._order()).offset(offset).limit(limit)
            )
            .mappings()
            .all()
        )
        ids = [row["scope_id"] for row in rows]
        rollups = {}
        children = {}
        if ids:
            aggregates = self.db.execute(
                select(
                    self.links.c.ancestor,
                    *(func.sum(n.c[key]).label(key) for key in COUNT_FIELDS),
                    func.min(n.c.started_at).label("started_at"),
                    case(
                        (func.bool_or(n.c.completed_at.is_(None)), None),
                        else_=func.max(n.c.completed_at),
                    ).label("completed_at"),
                    func.bool_or(n.c.observed.is_(None)).label("partial"),
                    func.bool_or(n.c.marked_missing.is_(None)).label("missing_partial"),
                    func.array_agg(func.distinct(n.c.status)).label("statuses"),
                )
                .join(n, n.c.scope_id == self.links.c.descendant)
                .where(self.links.c.ancestor.in_(ids))
                .group_by(self.links.c.ancestor)
            ).mappings()
            rollups = {row["ancestor"]: row for row in aggregates}
            children = dict(
                self.db.execute(
                    select(n.c.parent_scope_id, func.count())
                    .where(n.c.parent_scope_id.in_(ids), belongs)
                    .group_by(n.c.parent_scope_id)
                ).all()
            )
        options = list(self.db.scalars(select(n.c.status).distinct()).all())
        return ScanScopeReportPage(
            items=[
                self._item(
                    dict(row),
                    dict(rollups[row["scope_id"]]),
                    children.get(row["scope_id"], 0),
                )
                for row in rows
            ],
            total=total,
            available=bool(self.db.scalar(select(n.c.scope_id).limit(1))),
            status_options=options,
            missing_assessed=bool(
                self.db.scalar(
                    select(func.bool_and(n.c.missing_detection == "performed"))
                )
            ),
        )

    def _item(self, row: dict, aggregate: dict, children: int) -> ScanScopeReportItem:
        # Only known milestones become a timeline; activity messages never supply missing phases.
        milestones = [
            ScanScopeMilestone(key=key, label=label, at=row["milestones"][key])
            for key, label in PHASES.items()
            if key in row["milestones"]
        ]
        milestones.sort(key=lambda item: item.at)
        visibility = any(
            code in row["diagnostics"]
            or code in row["discovery"].get("diagnostics", {})
            for code in ("visibility_unverified", "browse_only_visibility")
        )
        missing_state = row["missing_detection"]
        information = (
            "Full coverage not verified"
            if visibility
            else "Not recorded"
            if row["origin"] != "retained"
            else "Partial assessment"
            if aggregate["missing_partial"] and children
            else "Reconciled"
            if missing_state == "performed"
            else (row["missing_reason"] or "Not assessed").replace("_", " ")
        )
        explanation = (
            "The observed count is valid, but the scan could not verify that it saw everything in this scope. "
            "Previously known assets were kept where the scan could not confirm they were gone."
            if visibility
            else "Historical missing-detection evidence and phase milestones were not recorded."
            if row["origin"] != "retained"
            else "Missing detection was not fully assessed: "
            + (row["missing_reason"] or "no assessment recorded").replace("_", " ")
            + "."
            if missing_state != "performed"
            else None
        )
        start, end = aggregate["started_at"], aggregate["completed_at"]
        statuses = aggregate["statuses"]
        status: ScopeReportStatus = "unknown"
        for value in STATUS_PRIORITY:
            if value in statuses:
                status = value
                break
        return ScanScopeReportItem(
            scope_id=row["scope_id"],
            parent_scope_id=row["parent_scope_id"],
            kind=row["kind"],
            name=row["name"],
            status=status,
            started_at=start,
            completed_at=end,
            duration_seconds=(end - start).total_seconds()
            if start is not None and end is not None and end >= start
            else None,
            children_count=children,
            counts=ScanScopeCounts.model_validate(aggregate),
            direct_counts=ScanScopeCounts.model_validate(row),
            partial=aggregate["partial"],
            missing_partial=aggregate["missing_partial"],
            missing_detection=missing_state,
            information=information,
            explanation=explanation,
            milestones=milestones,
            received_by_type=row["discovery"].get("received_by_type", {}),
            origin=row["origin"],
        )

    def csv(self) -> Iterator[str]:
        # One cursor snapshots the full filtered selection; exports contain direct counts, never duplicate rollups.
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "scope_id",
                "parent_scope_id",
                "kind",
                "name",
                "status",
                "started_at",
                "completed_at",
                *COUNT_FIELDS,
                "missing_detection",
                "missing_reason",
                "counts_basis",
                "origin",
            ]
        )
        yield output.getvalue()
        if self.nodes is None:
            return
        statement = (
            select(self.nodes)
            .where(self.nodes.c.scope_id.in_(select(self.matches.c.scope_id)))
            .order_by(*self._order())
            .execution_options(yield_per=500)
        )
        for row in self.db.execute(statement).mappings():
            output.seek(0)
            output.truncate()
            values = [
                row[key]
                for key in (
                    "scope_id",
                    "parent_scope_id",
                    "kind",
                    "name",
                    "status",
                    "started_at",
                    "completed_at",
                    *COUNT_FIELDS,
                    "missing_detection",
                    "missing_reason",
                )
            ]
            # Spreadsheet formulas can start after whitespace/control characters.
            safe = [
                "'" + value
                if isinstance(value, str)
                and value.lstrip().startswith(("=", "+", "-", "@"))
                else "Not assessed"
                if value is None and index == 11
                else "Not recorded"
                if value is None
                else value
                for index, value in enumerate(values)
            ]
            writer.writerow([*safe, "direct", row["origin"]])
            yield output.getvalue()
