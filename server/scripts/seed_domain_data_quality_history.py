"""Add denser archived observations to the original domain DAP quality window.

Run after scripts.seed_domain_data_quality:

    uv run python -m scripts.seed_domain_data_quality_history \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
from bisect import bisect_right
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityExecutionCreate, DataQualityResultInput
from app.data_quality.scoring import (
    POLICY_VERSION,
    calculate_asset_quality,
    classify_check_result,
)
from app.data_quality.service import create_seed_execution
from scripts.reference_domain_data_quality import DOMAIN_DQ_PROFILES
from scripts.seed_domain_data_quality import (
    INSTANCE,
    PROVIDER,
    _counts,
    _ensure_checks,
    _plan,
)

HISTORY_PREFIX = "domain-dq-history-v1:"
CADENCE_DAYS = {"high": 1, "medium_high": 1, "medium": 3, "low": 7}
Evidence = tuple[DataQualityResult, DataQualityExecution]


class HistoryReport(TypedDict):
    window_start: str
    window_end: str
    cadence_days: dict[str, int]
    created: dict[str, int]
    totals: dict[str, int]


def observation_times(start: datetime, tier: str) -> list[datetime]:
    """Keep the original 90-date window, with a maturity-specific cadence."""
    return [start + timedelta(days=day) for day in range(0, 90, CADENCE_DAYS[tier])]


def _previous(history: list[Evidence], at: datetime) -> Evidence | None:
    """Reuse the preceding observation rather than inventing retrospective outcomes."""
    index = bisect_right([row.executed_at for row, _ in history], at) - 1
    return history[index] if index >= 0 else None


def _historical_input(
    check: DataQualityCheck, history: list[Evidence], at: datetime
) -> DataQualityResultInput | None:
    """Never fill before monitoring, after its last evidence, or across stale gaps."""
    previous = _previous(history, at)
    if previous is None or at >= history[-1][0].executed_at:
        return None
    result, execution = previous
    if result.executed_at == at:
        return None
    classification, _ = classify_check_result(check, result, execution, at)
    if classification == "missing" or execution.execution_status != "completed":
        return None
    return DataQualityResultInput.model_validate(
        {
            "check_id": check.id,
            "outcome": result.outcome,
            "measured_value": result.measured_value,
            "measured_value_json": result.measured_value_json,
            "threshold_json": result.threshold_json,
            "message": "Synthetic demo history extension: repeated preceding observation.",
            "executed_at": at,
        }
    )


def _archive_assessment(
    db: Session,
    asset_id: int,
    checks: list[DataQualityCheck],
    histories: dict[int, list[Evidence]],
    at: datetime,
) -> None:
    """Score evidence as of the historical date without replacing today's snapshot."""
    evidence = {
        check.id: pair
        for check in checks
        if (pair := _previous(histories[check.id], at)) is not None
    }
    state = calculate_asset_quality(checks, evidence, at)
    db.add(
        DataQualityAssessment(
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
            record_status="archived",
            policy_version=POLICY_VERSION,
            assessed_at=at,
            evidence_hash=state.evidence_hash,
        )
    )


def seed(db: Session) -> HistoryReport:
    """Backfill only archived evidence in one transaction; reruns add nothing."""
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        plans, _ = _plan(db)
        ids = sorted(plan.asset.id for plan in plans)
        # Match ingestion's check locks so concurrent observations cannot interleave.
        existing_checks = list(
            db.scalars(
                select(DataQualityCheck)
                .where(DataQualityCheck.asset_id.in_(ids))
                .order_by(DataQualityCheck.id)
                .with_for_update(of=DataQualityCheck)
            )
        )
        if len(existing_checks) != sum(len(plan.rules) for plan in plans):
            raise RuntimeError("Run the original domain Data Quality seed first.")
        checks_by_asset = _ensure_checks(db, plans)
        before = _counts(db, ids)
        check_ids = [check.id for check in existing_checks]
        all_evidence = list(
            db.execute(
                select(DataQualityResult, DataQualityExecution)
                .join(DataQualityExecution)
                .where(DataQualityResult.check_id.in_(check_ids))
                .order_by(DataQualityResult.executed_at, DataQualityResult.execution_id)
            )
        )
        originals: dict[int, list[Evidence]] = defaultdict(list)
        original_dates: dict[int, set[datetime]] = defaultdict(set)
        assets_by_check = {check.id: check.asset_id for check in existing_checks}
        for result, execution in all_evidence:
            if (execution.external_execution_id or "").startswith("domain-dq-v1:"):
                originals[result.check_id].append((result, execution))
                original_dates[assets_by_check[result.check_id]].add(result.executed_at)
        if any(not original_dates[asset_id] for asset_id in ids):
            raise RuntimeError("Run the original domain Data Quality seed first.")
        start = min(at for dates in original_dates.values() for at in dates)
        end = start + timedelta(days=89)
        if max(
            at for dates in original_dates.values() for at in dates
        ) < end or end > datetime.now(UTC).replace(tzinfo=None):
            raise RuntimeError("The original 90-day history must be complete and past.")
        existing_executions = set(
            db.scalars(
                select(DataQualityExecution.external_execution_id).where(
                    DataQualityExecution.provider == PROVIDER,
                    DataQualityExecution.external_instance == INSTANCE,
                )
            )
        )
        assessment_dates = {
            (row.asset_id, row.assessed_at)
            for row in db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id.in_(ids)
                )
            )
        }
        added_dates: dict[int, list[datetime]] = defaultdict(list)
        for plan in plans:
            checks = checks_by_asset[plan.asset.id]
            tier = DOMAIN_DQ_PROFILES[plan.domain_key].tier
            identity = sha256(
                (plan.asset.external_qualified_name or "").encode()
            ).hexdigest()[:20]
            for at in observation_times(start, tier):
                execution_id = (
                    f"{HISTORY_PREFIX}{plan.source_code}:{identity}:{at:%Y%m%d}"
                )
                if (
                    at in original_dates[plan.asset.id]
                    or execution_id in existing_executions
                    or (plan.asset.id, at) in assessment_dates
                ):
                    continue
                rows = [
                    row
                    for check in checks
                    if (row := _historical_input(check, originals[check.id], at))
                    is not None
                ]
                if not rows:
                    continue
                create_seed_execution(
                    db,
                    DataQualityExecutionCreate(
                        provider=PROVIDER,
                        external_instance=INSTANCE,
                        external_execution_id=execution_id,
                        execution_status="completed",
                        started_at=at,
                        completed_at=at,
                        results=rows,
                    ),
                )
                added_dates[plan.asset.id].append(at)
        # Reload archived results after ingestion for true as-of historical scoring.
        histories: dict[int, list[Evidence]] = defaultdict(list)
        for result, execution in db.execute(
            select(DataQualityResult, DataQualityExecution)
            .join(DataQualityExecution)
            .where(DataQualityResult.check_id.in_(check_ids))
            .order_by(DataQualityResult.executed_at, DataQualityResult.execution_id)
        ):
            histories[result.check_id].append((result, execution))
            if (execution.external_execution_id or "").startswith(
                HISTORY_PREFIX
            ) and result.record_status != "archived":
                raise RuntimeError(
                    "History extension must not replace current results."
                )
        for asset_id, dates in added_dates.items():
            active = [
                check for check in checks_by_asset[asset_id] if check.status == "active"
            ]
            for at in dates:
                _archive_assessment(db, asset_id, active, histories, at)
        db.flush()
        after = _counts(db, ids)
        return {
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "cadence_days": CADENCE_DAYS,
            "created": {name: after[name] - before[name] for name in before},
            "totals": after,
        }


def main() -> None:
    """Require the same explicit non-production acknowledgement as the base seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Domain quality demo seeds cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {engine.url.database!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        report = seed(db)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
