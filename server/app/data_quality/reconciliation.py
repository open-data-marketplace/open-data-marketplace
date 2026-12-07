"""Explicit, auditable replacement of inconsistent current assessments."""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import AuditEvent, AuditSubject
from app.audit.writer import write_audit_event
from app.data_quality.model import DataQualityAssessment
from app.data_quality.scoring import (
    ASSESSMENT_FIELDS,
    load_asset_qualities,
    lock_quality_assets,
    recalculate_asset_assessments,
)


def reconcile_assessments(
    db: Session,
    asset_ids: list[int],
    *,
    apply: bool = False,
    now: datetime | None = None,
) -> list[dict[str, object]]:
    """Inspect one bounded batch; the caller commits corrections and audit together."""
    identifiers = sorted(set(asset_ids))
    if not identifiers or len(identifiers) > 500 or identifiers[0] <= 0:
        raise ValueError("Choose between 1 and 500 positive Asset IDs")
    if lock_quality_assets(db, identifiers) != identifiers:
        raise ValueError("One or more reconciliation Assets no longer exist")
    db.flush()
    assessed_at = now or datetime.now(UTC).replace(tzinfo=None)
    states = load_asset_qualities(db, identifiers, assessed_at, current=True)
    saved = {
        row.asset_id: row
        for row in db.scalars(
            select(DataQualityAssessment)
            .where(
                DataQualityAssessment.asset_id.in_(identifiers),
                DataQualityAssessment.record_status == "current",
            )
            .order_by(DataQualityAssessment.asset_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    differences: list[dict[str, object]] = []
    for asset_id in identifiers:
        current = saved.get(asset_id)
        old = (
            {field: getattr(current, field) for field in ASSESSMENT_FIELDS}
            if current is not None
            else None
        )
        new = {field: getattr(states[asset_id], field) for field in ASSESSMENT_FIELDS}
        if old == new:
            continue
        report: dict[str, object] = jsonable_encoder(
            {
                "asset_id": asset_id,
                "previous_assessment_id": current.id if current else None,
                "old": old,
                "new": new,
            },
            custom_encoder={Decimal: str},
        )
        if apply:
            replacement = recalculate_asset_assessments(
                db, [asset_id], commit=False, now=assessed_at
            )[asset_id]
            report["assessment_id"] = replacement.id
            write_audit_event(
                db,
                AuditEvent(
                    category="mutation",
                    operation="update",
                    subjects=(AuditSubject("data_asset", str(asset_id), "primary"),),
                    description="Reconciled the current Data Quality assessment.",
                    object_type="data_quality_assessment",
                    object_id=str(replacement.id),
                    metadata={"reconciliation": report},
                ),
            )
        differences.append(report)
    return differences
