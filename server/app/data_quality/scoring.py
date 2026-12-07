"""Calculate and persist deterministic, per-Asset Data Quality snapshots."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, cast, func, literal, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import Subquery

from app.assets.model import Asset
from app.core.database.types import String
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)

POLICY_VERSION = "1"
DEFAULT_FRESHNESS_HOURS = 24
MINIMUM_COVERAGE = Decimal("80")
# Shared policy metadata and both scoring implementations use the same unchanged RAG bands.
RED_SCORE_THRESHOLD = Decimal("80")
GREEN_SCORE_THRESHOLD = Decimal("95")
SCORE_QUANTUM = Decimal("0.01")
OUTCOME_SCORES = {
    "pass": Decimal("100"),
    "warn": Decimal("50"),
    "fail": Decimal("0"),
}
ASSESSMENT_FIELDS = (
    "evidence_hash",
    "score",
    "coverage",
    "rag_status",
    "total_checks",
    "passed_checks",
    "warned_checks",
    "failed_checks",
    "error_checks",
    "missing_checks",
)


@dataclass(frozen=True)
class QualityState:
    score: Decimal | None
    coverage: Decimal
    rag_status: str
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    latest_execution_at: datetime | None
    critical_failure: bool
    evidence_hash: str


def _rounded(value: Decimal) -> Decimal:
    return value.quantize(SCORE_QUANTUM, rounding=ROUND_HALF_UP)


def classify_check_result(
    check: DataQualityCheck,
    result: DataQualityResult | None,
    execution: DataQualityExecution | None,
    now: datetime,
) -> tuple[str, bool]:
    """Explain a check using the same execution and freshness rules as its score."""
    if result is None:
        return "missing", False
    if result.outcome == "error" or (
        execution is not None and execution.execution_status in {"failed", "cancelled"}
    ):
        return "error", False
    if execution is None or execution.execution_status != "completed":
        return "missing", False
    freshness_hours = check.freshness_interval_hours or DEFAULT_FRESHNESS_HOURS
    if result.executed_at < now - timedelta(hours=freshness_hours):
        return "missing", False
    if result.outcome not in OUTCOME_SCORES:
        return "error", False
    return result.outcome, result.outcome == "fail" and check.severity == "critical"


def check_outcome_expression(now: datetime):
    """SQL counterpart of classification for filtering/sorting before pagination.

    Keep the precedence and freshness boundary identical to classify_check_result;
    Database integration tests compare both for every execution/outcome state.
    """
    return case(
        (DataQualityResult.id.is_(None), "not_evaluated"),
        (
            or_(
                DataQualityResult.outcome == "error",
                DataQualityExecution.execution_status.in_(["failed", "cancelled"]),
            ),
            "error",
        ),
        (
            or_(
                DataQualityExecution.id.is_(None),
                DataQualityExecution.execution_status != "completed",
                DataQualityResult.executed_at
                < (
                    literal(now)
                    - func.make_interval(
                        0,
                        0,
                        0,
                        0,
                        func.coalesce(
                            DataQualityCheck.freshness_interval_hours,
                            DEFAULT_FRESHNESS_HOURS,
                        ),
                    )
                ),
            ),
            "not_evaluated",
        ),
        else_=cast(DataQualityResult.outcome, String),
    )


def asset_quality_projection(now: datetime) -> Subquery:
    """Score current evidence in SQL without locking Assets or writing snapshots."""
    evidence = (
        select(
            DataQualityCheck.asset_id,
            DataQualityCheck.status,
            DataQualityCheck.weight,
            DataQualityCheck.severity,
            check_outcome_expression(now).label("outcome"),
            DataQualityResult.executed_at,
        )
        .outerjoin(
            DataQualityResult,
            DataQualityResult.current_check_id == DataQualityCheck.id,
        )
        .outerjoin(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .subquery()
    )
    active = evidence.c.status == "active"
    eligible = active & evidence.c.outcome.in_(OUTCOME_SCORES)
    outcome_score = case(OUTCOME_SCORES, value=evidence.c.outcome, else_=0)
    counts = (
        select(
            evidence.c.asset_id,
            func.sum(case((active, 1), else_=0)).label("total_checks"),
            *(
                func.sum(
                    case((active & (evidence.c.outcome == outcome), 1), else_=0)
                ).label(label)
                for outcome, label in (
                    ("pass", "passed_checks"),
                    ("warn", "warned_checks"),
                    ("fail", "failed_checks"),
                    ("error", "error_checks"),
                    ("not_evaluated", "missing_checks"),
                )
            ),
            func.sum(
                case((eligible, evidence.c.weight * outcome_score), else_=0)
            ).label("weighted_score"),
            func.sum(case((eligible, evidence.c.weight), else_=0)).label(
                "eligible_weight"
            ),
            func.max(
                case(
                    (
                        active
                        & (evidence.c.outcome == "fail")
                        & (evidence.c.severity == "critical"),
                        1,
                    ),
                    else_=0,
                )
            ).label("critical_failure"),
            # Last execution includes inactive checks, as in the inventory contract.
            func.max(evidence.c.executed_at).label("last_execution_at"),
        )
        .group_by(evidence.c.asset_id)
        .subquery()
    )
    score = func.round(
        counts.c.weighted_score / func.nullif(counts.c.eligible_weight, 0), 2
    )
    coverage = func.coalesce(
        func.round(
            100
            * (counts.c.passed_checks + counts.c.warned_checks + counts.c.failed_checks)
            / func.nullif(counts.c.total_checks, 0),
            2,
        ),
        0,
    )
    rag = rag_status_expression(score, coverage, counts.c.critical_failure)
    return select(
        counts.c.asset_id,
        score.label("score"),
        coverage.label("coverage"),
        rag.label("rag_status"),
        counts.c.total_checks,
        counts.c.passed_checks,
        counts.c.warned_checks,
        counts.c.failed_checks,
        counts.c.error_checks,
        counts.c.missing_checks,
        counts.c.critical_failure,
        counts.c.last_execution_at,
    ).subquery()


def calculate_asset_quality(
    checks: list[DataQualityCheck],
    current_results: dict[int, tuple[DataQualityResult, DataQualityExecution]],
    now: datetime | None = None,
) -> QualityState:
    """Score only fresh, completed evidence while keeping failures and gaps distinct."""
    assessed_at = now or datetime.now(UTC).replace(tzinfo=None)
    if assessed_at.tzinfo is not None:
        assessed_at = assessed_at.astimezone(UTC).replace(tzinfo=None)

    counts = {"pass": 0, "warn": 0, "fail": 0, "error": 0, "missing": 0}
    weighted_score = Decimal("0")
    eligible_weight = Decimal("0")
    latest_execution_at: datetime | None = None
    critical_failure = False
    evidence: list[dict[str, object]] = []

    for check in sorted(checks, key=lambda row: row.id):
        pair = current_results.get(check.id)
        result, execution = pair if pair is not None else (None, None)
        classification, critical = classify_check_result(
            check, result, execution, assessed_at
        )
        counts[classification] += 1
        critical_failure = critical_failure or critical
        if result is not None:
            latest_execution_at = max(
                latest_execution_at or result.executed_at, result.executed_at
            )
        if classification in OUTCOME_SCORES:
            weighted_score += check.weight * OUTCOME_SCORES[classification]
            eligible_weight += check.weight
        evidence.append(
            {
                "check": check.id,
                "name": check.name,
                "check_type": check.check_type,
                "definition": check.definition,
                "weight": str(check.weight),
                "severity": check.severity,
                "freshness": check.freshness_interval_hours,
                "result": result.id if result is not None else None,
                "outcome": result.outcome if result is not None else None,
                "executed_at": (
                    result.executed_at.isoformat() if result is not None else None
                ),
                "execution_status": (
                    execution.execution_status if execution is not None else None
                ),
                "classification": classification,
            }
        )

    total_checks = len(checks)
    eligible_checks = counts["pass"] + counts["warn"] + counts["fail"]
    coverage = (
        _rounded(Decimal(eligible_checks) * Decimal("100") / Decimal(total_checks))
        if total_checks
        else Decimal("0.00")
    )
    score = _rounded(weighted_score / eligible_weight) if eligible_weight else None

    if critical_failure:
        rag_status = "red"
    elif score is None or coverage < MINIMUM_COVERAGE:
        rag_status = "unknown"
    elif score < RED_SCORE_THRESHOLD:
        rag_status = "red"
    elif score < GREEN_SCORE_THRESHOLD:
        rag_status = "amber"
    else:
        rag_status = "green"

    evidence_hash = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return QualityState(
        score=score,
        coverage=coverage,
        rag_status=rag_status,
        total_checks=total_checks,
        passed_checks=counts["pass"],
        warned_checks=counts["warn"],
        failed_checks=counts["fail"],
        error_checks=counts["error"],
        missing_checks=counts["missing"],
        latest_execution_at=latest_execution_at,
        critical_failure=critical_failure,
        evidence_hash=evidence_hash,
    )


def load_asset_quality(
    db: Session, asset_id: int, now: datetime | None = None
) -> QualityState:
    return load_asset_qualities(db, [asset_id], now)[asset_id]


def load_asset_qualities(
    db: Session,
    asset_ids: list[int],
    now: datetime | None = None,
    *,
    current: bool = False,
) -> dict[int, QualityState]:
    if not asset_ids:
        return {}
    checks_by_asset: dict[int, list[DataQualityCheck]] = {
        asset_id: [] for asset_id in asset_ids
    }
    checks, results = load_quality_evidence(db, asset_ids, current=current)
    for check in checks:
        checks_by_asset[check.asset_id].append(check)
    return {
        asset_id: calculate_asset_quality(asset_checks, results, now)
        for asset_id, asset_checks in checks_by_asset.items()
    }


def load_quality_evidence(
    db: Session, asset_ids: list[int], *, current: bool = False
) -> tuple[
    list[DataQualityCheck], dict[int, tuple[DataQualityResult, DataQualityExecution]]
]:
    """Use current, refreshed evidence only when persisting a locked Asset assessment."""
    statement = (
        select(DataQualityCheck)
        .where(
            DataQualityCheck.asset_id.in_(asset_ids),
            DataQualityCheck.status == "active",
        )
        .order_by(DataQualityCheck.asset_id, DataQualityCheck.id)
    )
    if current:
        # Asset ownership is already locked; these reads bypass an older authentication snapshot.
        statement = statement.with_for_update(read=True).execution_options(
            populate_existing=True
        )
    checks = list(db.scalars(statement))
    results: dict[int, tuple[DataQualityResult, DataQualityExecution]] = {}
    if checks:
        evidence = (
            select(DataQualityResult, DataQualityExecution)
            .join(
                DataQualityExecution,
                DataQualityExecution.id == DataQualityResult.execution_id,
            )
            .where(
                DataQualityResult.current_check_id.in_([check.id for check in checks])
            )
            .order_by(DataQualityResult.check_id)
        )
        if current:
            evidence = evidence.with_for_update(read=True).execution_options(
                populate_existing=True
            )
        for result, execution in db.execute(evidence):
            results[result.check_id] = (result, execution)
    return checks, results


def lock_quality_assets(db: Session, asset_ids: list[int]) -> list[int]:
    """Quality mutations acquire all Asset locks in ID order before check/execution locks."""
    if not asset_ids:
        return []
    # Do not autoflush a pending check change before its Asset has been serialized.
    with db.no_autoflush:
        return list(
            db.scalars(
                select(Asset.id)
                .where(Asset.id.in_(sorted(set(asset_ids))))
                .order_by(Asset.id)
                .with_for_update()
            )
        )


def recalculate_asset_assessment(
    db: Session,
    asset_id: int,
    *,
    commit: bool = True,
    now: datetime | None = None,
) -> DataQualityAssessment | None:
    """Replace one current snapshot only when its scoring evidence has changed."""
    return recalculate_asset_assessments(db, [asset_id], commit=commit, now=now).get(
        asset_id
    )


def recalculate_asset_assessments(
    db: Session,
    asset_ids: list[int],
    *,
    commit: bool = True,
    now: datetime | None = None,
) -> dict[int, DataQualityAssessment]:
    """Lock and replace a set of Asset snapshots inside one database transaction."""
    if not asset_ids:
        return {}
    locked_ids = lock_quality_assets(db, asset_ids)
    # Current reads must retain the caller's own pending changes instead of refreshing over them.
    db.flush()
    assessed_at = now or datetime.now(UTC).replace(tzinfo=None)
    if assessed_at.tzinfo is not None:
        assessed_at = assessed_at.astimezone(UTC).replace(tzinfo=None)
    states = load_asset_qualities(db, locked_ids, assessed_at, current=True)
    current_by_asset = {
        assessment.asset_id: assessment
        for assessment in db.scalars(
            select(DataQualityAssessment)
            .where(
                DataQualityAssessment.asset_id.in_(locked_ids),
                DataQualityAssessment.record_status == "current",
            )
            .order_by(DataQualityAssessment.asset_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    changed: dict[int, DataQualityAssessment] = {}
    for asset_id in locked_ids:
        state = states[asset_id]
        current = current_by_asset.get(asset_id)
        if current is not None and all(
            getattr(current, field) == getattr(state, field)
            for field in ASSESSMENT_FIELDS
        ):
            changed[asset_id] = current
            continue
        if current is not None:
            current.record_status = "archived"
        assessment = DataQualityAssessment(
            asset_id=asset_id,
            score=state.score,
            coverage=state.coverage,
            rag_status=state.rag_status,
            total_checks=state.total_checks,
            passed_checks=state.passed_checks,
            warned_checks=state.warned_checks,
            failed_checks=state.failed_checks,
            error_checks=state.error_checks,
            missing_checks=state.missing_checks,
            record_status="current",
            policy_version=POLICY_VERSION,
            # Match DATETIME precision without rounding a new snapshot into the future.
            assessed_at=assessed_at.replace(microsecond=0),
            evidence_hash=state.evidence_hash,
        )
        db.add(assessment)
        changed[asset_id] = assessment
    db.flush()
    if commit:
        db.commit()
    return changed


def rag_status_expression(score, coverage, critical_failure):
    # SQL summaries share the established critical override, evidence floor and RAG bands.
    return case(
        (critical_failure == 1, "red"),
        (or_(score.is_(None), coverage < MINIMUM_COVERAGE), "unknown"),
        (score < RED_SCORE_THRESHOLD, "red"),
        (score < GREEN_SCORE_THRESHOLD, "amber"),
        else_="green",
    )


def product_quality_projection(
    now: datetime, *, discoverable_only: bool = False
) -> Subquery:
    """Read the canonical direct-Asset Product calculation without writing snapshots or loading history."""
    from app.data_products.model import DataProductAsset

    # Current-check evidence handles freshness, failed executions and disabled checks before aggregation.
    assets = asset_quality_projection(now)
    valid = assets.c.score.is_not(None) & (assets.c.rag_status != "unknown")
    totals_query = (
        select(
            DataProductAsset.data_product_id.label("product_id"),
            func.count(Asset.id).label("total_assets"),
            func.sum(case((valid, 1), else_=0)).label("valid_assets"),
            func.round(func.avg(case((valid, assets.c.score), else_=None)), 2).label(
                "score"
            ),
            func.round(func.avg(func.coalesce(assets.c.coverage, 0)), 2).label(
                "coverage"
            ),
            func.max(func.coalesce(assets.c.critical_failure, 0)).label(
                "critical_failure"
            ),
        )
        .join(Asset, Asset.id == DataProductAsset.asset_id)
        .outerjoin(assets, assets.c.asset_id == Asset.id)
        .group_by(DataProductAsset.data_product_id)
    )
    # Markdown discovery excludes retired Assets from product evidence and coverage.
    if discoverable_only:
        totals_query = totals_query.where(Asset.marketplace_retired_at.is_(None))
    totals = totals_query.subquery()
    return select(
        totals,
        rag_status_expression(
            totals.c.score, totals.c.coverage, totals.c.critical_failure
        ).label("rag_status"),
    ).subquery()
