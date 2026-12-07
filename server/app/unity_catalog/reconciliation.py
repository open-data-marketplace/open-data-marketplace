"""Read-only findings derived from retained Unity scan evidence."""

from datetime import datetime
from typing import Literal
from urllib.parse import unquote

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.authorization.policy import is_admin
from app.connectors.errors import ConnectorDiscoveryError
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.service import get_source_system
from app.unity_catalog.marketplace_catalogs import UNITY_SOURCE_TYPES
from app.unity_catalog.sync.enumeration_evidence import for_locators
from app.users.model import User

FindingStatus = Literal["access_denied", "not_seen", "confirmed_missing"]
KINDS = {"catalog": 1, "schema": 2, "table": 3, "view": 3}
REVIEW_SCANS = 3


class UnityReconciliationFinding(BaseModel):
    # Keep path segments separate so names containing dots or slashes remain unambiguous.
    asset_id: int
    kind: str
    path: list[str]
    status: FindingStatus
    last_seen_at: datetime | None
    scan_ids: list[int]


class UnityReconciliationRead(BaseModel):
    findings: list[UnityReconciliationFinding]
    evidence_available: bool


def _evidence(
    db: Session, run: SourceSystemSyncRun, locators: list[str]
) -> dict[tuple[str | None, str], set[str]]:
    # Keep overlapping receipts conservative and use the accepted-epoch reader for compact runs.
    result: dict[tuple[str | None, str], set[str]] = {}
    for item in for_locators(db, run, locators):
        for kind in item.asset_type_codes:
            result.setdefault((item.container_identity, kind), set()).add(item.status)
    return result


def _finding_status(
    asset_status: str,
    locator: str,
    kind: str,
    last_seen: datetime | None,
    runs: list[SourceSystemSyncRun],
    evidence: list[dict[tuple[str | None, str], set[str]]],
) -> tuple[FindingStatus, list[int]] | None:
    if asset_status == "missing":
        return "confirmed_missing", []

    # A namespace can be seen in its parent while access to its child listing is denied.
    child_kinds = ("schema",) if kind == "catalog" else ("table", "view")
    if (
        evidence
        and kind in {"catalog", "schema"}
        and any(
            "forbidden" in evidence[0].get((locator, child_kind), set())
            for child_kind in child_kinds
        )
    ):
        started = runs[0].started_at
        if started and (last_seen is None or last_seen <= started):
            return "access_denied", [runs[0].id]
    # Repeated omissions require exact parent coverage from each comparable run.
    parent = None if kind == "catalog" else locator.rsplit("/", 1)[0]
    if len(runs) != REVIEW_SCANS or last_seen is None:
        return None
    for run, populations in zip(runs, evidence, strict=True):
        if (
            run.started_at is None
            or last_seen >= run.started_at
            or populations.get((parent, kind), set()) not in ({"limited"}, {"complete"})
        ):
            return None
    return "not_seen", [run.id for run in runs]


def read_reconciliation(
    db: Session, source_id: int, actor: User
) -> UnityReconciliationRead:
    # Treat scan evidence like source administration diagnostics.
    if not is_admin(actor):
        raise HTTPException(
            403, "Only administrators can view Unity Catalog reconciliation"
        )
    source = get_source_system(source_id, db)
    if source.source_type not in UNITY_SOURCE_TYPES:
        raise HTTPException(422, "Reconciliation requires a Unity Catalog Source")

    # Compare source-wide metadata runs so a deliberately narrow scan cannot create omissions.
    requested = SourceSystemSyncRun.scope_json["requested"]
    runs = list(
        db.scalars(
            select(SourceSystemSyncRun)
            .where(
                SourceSystemSyncRun.source_system_id == source_id,
                SourceSystemSyncRun.job_kind == "sync",
                SourceSystemSyncRun.status.in_(("succeeded", "partially_succeeded")),
                SourceSystemSyncRun.started_at.is_not(None),
                requested["include_tables"].as_boolean().is_not(None),
                requested["catalogs"].as_string().is_(None),
                requested["schemas"].as_string().is_(None),
            )
            .order_by(
                SourceSystemSyncRun.started_at.desc(), SourceSystemSyncRun.id.desc()
            )
            .limit(REVIEW_SCANS)
        )
    )
    if runs:
        latest = runs[0]
        if any(
            run.scan_policy_id != latest.scan_policy_id
            or run.mapping_snapshot != latest.mapping_snapshot
            or (run.scope_json or {}).get("requested")
            != (latest.scope_json or {}).get("requested")
            for run in runs[1:]
        ):
            runs = [latest]

    # Read only structural inventory, in windows that also bound receipt lookups.
    statement = (
        select(
            Asset.id,
            Asset.external_qualified_name,
            Asset.status,
            Asset.last_seen_at,
            AssetType.code,
        )
        .join(AssetType)
        .where(
            Asset.source_system_id == source_id,
            Asset.origin == "discovered",
            Asset.scan_eligible.is_(True),
            Asset.status.in_(("active", "deprecated", "missing")),
            AssetType.code.in_(KINDS),
            Asset.external_qualified_name.is_not(None),
            or_(
                Asset.status == "missing",
                AssetType.code.in_(("catalog", "schema")),
                Asset.last_seen_at < runs[-1].started_at
                if runs and runs[-1].started_at is not None
                else false(),
            ),
        )
        .order_by(Asset.id)
        .limit(128)
    )
    findings: list[UnityReconciliationFinding] = []
    evidence_available = bool(runs)
    cursor = 0
    while rows := db.execute(statement.where(Asset.id > cursor)).all():
        cursor = rows[-1].id
        locators = [
            row.external_qualified_name for row in rows if row.external_qualified_name
        ]
        try:
            evidence = [_evidence(db, run, locators) for run in runs]
        except ConnectorDiscoveryError:
            # Pruned or unverifiable receipts cannot create findings from stale inventory alone.
            evidence_available = False
            runs = []
            evidence = []
            findings = [item for item in findings if item.status == "confirmed_missing"]
        for asset_id, locator, asset_status, last_seen, kind in rows:
            if not locator or not locator.startswith("unity_catalog://"):
                continue
            path = [unquote(segment) for segment in locator.split("/")[3:]]
            if len(path) != KINDS[kind]:
                continue
            result = _finding_status(
                asset_status, locator, kind, last_seen, runs, evidence
            )
            if result is not None:
                status, scan_ids = result
                findings.append(
                    UnityReconciliationFinding(
                        asset_id=asset_id,
                        kind=kind,
                        path=path,
                        status=status,
                        last_seen_at=last_seen,
                        scan_ids=scan_ids,
                    )
                )

    # One access denial explains the whole affected branch, regardless of earlier omissions.
    blocked = {tuple(item.path) for item in findings if item.status == "access_denied"}
    return UnityReconciliationRead(
        findings=[
            item
            for item in findings
            if item.status == "confirmed_missing"
            or all(
                tuple(item.path[:size]) not in blocked
                for size in range(1, len(item.path))
            )
        ],
        evidence_available=evidence_available,
    )
