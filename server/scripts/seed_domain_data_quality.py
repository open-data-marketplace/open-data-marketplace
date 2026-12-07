"""Seed synthetic quality evidence and history for the ten domain DAPs.

Run after the domain Products, Product terms and DAP Database hierarchy:

    uv run python -m scripts.seed_domain_data_quality \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import TypedDict

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProductAsset
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityExecutionCreate, DataQualityResultInput
from app.data_quality.scoring import (
    QualityState,
    load_asset_qualities,
    recalculate_asset_assessments,
)
from app.data_quality.service import create_seed_execution
from scripts.reference_domain_data_products import PRODUCTS, SEED_MARKER
from scripts.reference_domain_data_quality import (
    DOMAIN_DQ_PROFILES,
    HISTORY_OFFSETS,
    RuleSpec,
    has_evidence,
    history_outcome,
    rule_specs,
    selected_indices,
)
from scripts.seed_dap_technical_assets import (
    BASE_DOMAIN_ASSETS,
    DOMAIN_ASSETS,
    SEED_METADATA_KEY,
    SEED_VERSION,
    _columns_for_table,
    _qualified_name,
    _resolve_prerequisites,
)
from scripts.seed_domain_data_product_terms import _resolve_domains_and_products

PROVIDER = "marketplace-demo"
INSTANCE = "marketplace-domain-quality-v1"
MARKER = "[Marketplace domain DAP quality demo seed v1]"


class SeedReport(TypedDict):
    domains: list[dict[str, object]]
    totals: dict[str, int]
    examples: list[dict[str, object]]
    created: dict[str, int]
    reference_time: str


@dataclass(frozen=True)
class TablePlan:
    domain_key: str
    domain_name: str
    source_code: str
    asset: Asset
    scenario: str
    rules: tuple[RuleSpec, ...]


def _identity(asset: Asset, rule: RuleSpec) -> str:
    """Use source identities, never database-generated IDs, to identify rules."""
    if not asset.external_qualified_name:
        raise RuntimeError(f"Demo table {asset.name!r} has no stable source identity.")
    digest = sha256(f"{asset.external_qualified_name}:{rule.key}".encode()).hexdigest()
    return f"domain-dq-v1:{digest}"


def _plan(db: Session) -> tuple[list[TablePlan], dict[str, list[Asset]]]:
    """Resolve the actual DAP, Product and containment links before planning writes."""
    resolved = _resolve_prerequisites(db)
    domains, products, _ = _resolve_domains_and_products(db)
    if set(DOMAIN_DQ_PROFILES) != set(resolved):
        raise RuntimeError("Quality profiles must match the declared Data Domains.")
    assets_by_domain: dict[str, list[Asset]] = {}
    plans = []
    for definition in DOMAIN_ASSETS:
        domain, source, _ = resolved[definition.domain_key]
        if not source.is_active:
            raise RuntimeError(f"DAP {source.code!r} must be active.")
        profile = DOMAIN_DQ_PROFILES[definition.domain_key]
        assets = list(
            db.scalars(
                select(Asset)
                .options(joinedload(Asset.asset_type))
                .where(
                    Asset.source_system_id == source.id,
                )
            )
        )
        seeded = {
            asset.external_qualified_name: asset
            for asset in assets
            if (asset.metadata_json or {}).get(SEED_METADATA_KEY) == SEED_VERSION
            and (asset.external_qualified_name or "").split("/")[3:4]
            == [definition.catalog_name]
        }
        assets_by_domain[definition.domain_key] = list(seeded.values())
        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains",
                AssetRelationshipType.is_active.is_(True),
            )
        )
        if contains is None:
            raise RuntimeError("An active Contains relationship type is required.")
        edges = list(
            db.scalars(
                select(AssetRelationship).where(
                    AssetRelationship.relationship_type_id == contains.id,
                    AssetRelationship.source_asset_id.in_(
                        [asset.id for asset in assets]
                    )
                    | AssetRelationship.target_asset_id.in_(
                        [asset.id for asset in assets]
                    ),
                )
            )
        )
        parents: dict[int, list[int]] = defaultdict(list)
        children: dict[int, set[int]] = defaultdict(set)
        for edge in edges:
            parents[edge.target_asset_id].append(edge.source_asset_id)
            children[edge.source_asset_id].add(edge.target_asset_id)
        selected = dict(
            zip(
                selected_indices(
                    len(
                        next(
                            d
                            for d in BASE_DOMAIN_ASSETS
                            if d.domain_key == definition.domain_key
                        ).tables
                    ),
                    len(profile.check_counts),
                ),
                zip(profile.check_counts, profile.scenarios, strict=True),
                strict=True,
            )
        )
        tables = {}
        for index, table in enumerate(definition.tables):
            qualified_name = _qualified_name(
                source.code,
                definition.catalog_name,
                definition.schemas[table.schema_index],
                table.name,
            )
            asset = seeded.get(qualified_name)
            if (
                asset is None
                or asset.name != table.name
                or asset.asset_type.code != "table"
                or asset.status != "active"
                or asset.origin != "discovered"
                or parents[asset.id]
                != [
                    seeded[
                        _qualified_name(
                            source.code,
                            definition.catalog_name,
                            definition.schemas[table.schema_index],
                        )
                    ].id
                ]
            ):
                raise RuntimeError(
                    f"Seeded table {qualified_name!r} has missing or conflicting hierarchy."
                )
            columns = _columns_for_table(table, index)
            expected_column_ids = {
                column_asset.id
                for column in columns
                if (column_asset := seeded.get(f"{qualified_name}/{column.name}"))
                is not None
                and column_asset.asset_type.code == "column"
            }
            if (
                len(expected_column_ids) != len(columns)
                or children[asset.id] != expected_column_ids
            ):
                raise RuntimeError(
                    f"Seeded table {qualified_name!r} has unexpected columns."
                )
            tables[table.name] = asset
            if index in selected:
                count, scenario = selected[index]
                specs = rule_specs(table.name, columns, count, scenario)
                if index == min(selected):
                    specs += (
                        replace(
                            specs[0],
                            key="legacy_identifier",
                            name=f"{specs[0].name} (Legacy)",
                            status="deprecated",
                        ),
                        replace(
                            specs[0],
                            key="paused_identifier",
                            name=f"{specs[0].name} (Paused)",
                            status="inactive",
                        ),
                    )
                plans.append(
                    TablePlan(
                        definition.domain_key,
                        domain.name,
                        source.code,
                        asset,
                        scenario,
                        specs,
                    )
                )
        for product_definition in PRODUCTS:
            if product_definition.domain_key != definition.domain_key:
                continue
            product = products[product_definition.key]
            if (
                domains[definition.domain_key].id != domain.id
                or SEED_MARKER not in product.definition
            ):
                raise RuntimeError("Product and DAP domains do not match.")
            links = set(
                db.scalars(
                    select(DataProductAsset.asset_id).where(
                        DataProductAsset.data_product_id == product.id,
                    )
                )
            )
            if links != {
                tables[name].id for name in product_definition.technical_tables
            }:
                raise RuntimeError(
                    f"Product {product.name!r} has unexpected technical Asset links."
                )
    return plans, assets_by_domain


def _ensure_checks(
    db: Session, plans: list[TablePlan]
) -> dict[int, list[DataQualityCheck]]:
    """Create missing rules; refuse to rewrite curated or unrelated quality records."""
    by_asset: dict[int, list[DataQualityCheck]] = defaultdict(list)
    for check in db.scalars(
        select(DataQualityCheck).where(
            DataQualityCheck.asset_id.in_([plan.asset.id for plan in plans]),
        )
    ):
        by_asset[check.asset_id].append(check)
    result = {}
    for plan in plans:
        expected = {_identity(plan.asset, spec): spec for spec in plan.rules}
        existing = {}
        for check in by_asset[plan.asset.id]:
            if (
                check.provider != PROVIDER
                or check.external_instance != INSTANCE
                or check.external_check_id not in expected
                or check.description != MARKER
            ):
                raise RuntimeError(
                    f"Refusing to alter unrelated quality evidence on {plan.asset.name!r}."
                )
            existing[check.external_check_id] = check
        checks = []
        for identity, spec in expected.items():
            freshness = 24 if plan.scenario in {"unknown", "stale"} else 24 * 21
            fields = {
                "name": spec.name,
                "description": MARKER,
                "check_type": spec.check_type,
                "definition": spec.definition,
                "severity": spec.severity,
                "weight": spec.weight,
                "status": spec.status,
                "freshness_interval_hours": freshness,
            }
            check = existing.get(identity)
            if check is None:
                check = DataQualityCheck(
                    asset_id=plan.asset.id,
                    provider=PROVIDER,
                    external_instance=INSTANCE,
                    external_check_id=identity,
                    **fields,
                )
                db.add(check)
            elif any(getattr(check, field) != value for field, value in fields.items()):
                raise RuntimeError(
                    f"Seeded check {check.name!r} was curated; preserving it and stopping."
                )
            checks.append(check)
        result[plan.asset.id] = checks
    db.flush()
    check_ids = [check.id for checks in result.values() for check in checks]
    foreign_evidence = db.scalar(
        select(DataQualityResult.id)
        .join(DataQualityExecution)
        .where(
            DataQualityResult.check_id.in_(check_ids),
            (DataQualityExecution.provider != PROVIDER)
            | (DataQualityExecution.external_instance_key != INSTANCE),
        )
        .limit(1)
    )
    if foreign_evidence is not None:
        raise RuntimeError(
            "Seeded checks have external evidence; preserving it and stopping."
        )
    return result


def _result(
    check: DataQualityCheck,
    spec: RuleSpec,
    scenario: str,
    step: int,
    index: int,
    at: datetime,
) -> DataQualityResultInput:
    """Keep the displayed measurement, thresholds and outcome mutually understandable."""
    outcome = history_outcome(scenario, step, index)
    if spec.check_type == "completeness":
        values = {"pass": 100, "warn": 96, "fail": 80}
        threshold = {"unit": "percent", "pass_at_least": 99, "warn_at_least": 95}
    elif spec.check_type == "freshness":
        values = {"pass": 1, "warn": 30, "fail": 96}
        threshold = {"unit": "hours", "pass_at_most": 24, "warn_at_most": 48}
    else:
        values = {"pass": 0, "warn": 1, "fail": 12}
        threshold = {"unit": "records", "pass_at_most": 0, "warn_at_most": 2}
    return DataQualityResultInput(
        check_id=check.id,
        outcome=outcome,
        measured_value=Decimal(values[outcome]) if outcome != "error" else None,
        threshold_json=threshold,
        message=(
            f"Synthetic demo: {spec.name}; {outcome}."
            if outcome != "error"
            else "Synthetic demo: source observation could not be collected."
        ),
        executed_at=at,
    )


def _counts(db: Session, asset_ids: list[int]) -> dict[str, int]:
    """Count only this seed's evidence and its monitored-Asset snapshots."""
    checks = select(DataQualityCheck.id).where(
        DataQualityCheck.provider == PROVIDER,
        DataQualityCheck.external_instance == INSTANCE,
        DataQualityCheck.asset_id.in_(asset_ids),
    )
    return {
        "checks": db.scalar(select(func.count()).select_from(checks.subquery())) or 0,
        "executions": db.scalar(
            select(func.count(DataQualityExecution.id)).where(
                DataQualityExecution.provider == PROVIDER,
                DataQualityExecution.external_instance == INSTANCE,
            )
        )
        or 0,
        "results": db.scalar(
            select(func.count(DataQualityResult.id)).where(
                DataQualityResult.check_id.in_(checks)
            )
        )
        or 0,
        "assessments": db.scalar(
            select(func.count(DataQualityAssessment.id)).where(
                DataQualityAssessment.asset_id.in_(asset_ids)
            )
        )
        or 0,
    }


def _summary(
    db: Session,
    plans: list[TablePlan],
    assets_by_domain: dict[str, list[Asset]],
    now: datetime,
) -> SeedReport:
    """Report observed domain differences through the production scoring policy."""
    states = load_asset_qualities(db, [plan.asset.id for plan in plans], now)
    checks = list(
        db.scalars(
            select(DataQualityCheck).where(
                DataQualityCheck.provider == PROVIDER,
                DataQualityCheck.external_instance == INSTANCE,
            )
        )
    )
    summaries = []
    for key, assets in assets_by_domain.items():
        domain_plans = [plan for plan in plans if plan.domain_key == key]
        table_count = sum(asset.asset_type.code == "table" for asset in assets)
        quality = [states[plan.asset.id] for plan in domain_plans]
        ids = [plan.asset.id for plan in domain_plans]
        active = [
            check
            for check in checks
            if check.asset_id in ids and check.status == "active"
        ]
        counts = _counts(db, ids)
        executions = (
            db.scalar(
                select(func.count(func.distinct(DataQualityResult.execution_id))).where(
                    DataQualityResult.check_id.in_(
                        [check.id for check in checks if check.asset_id in ids]
                    ),
                )
            )
            or 0
        )
        scores = [
            state.score
            for state in quality
            if state.score is not None and state.rag_status != "unknown"
        ]
        rag = Counter(state.rag_status for state in quality)
        rag["unknown"] += table_count - len(quality)
        summaries.append(
            {
                "domain": domain_plans[0].domain_name,
                "tier": DOMAIN_DQ_PROFILES[key].tier,
                "technical_assets": len(assets),
                "tables": table_count,
                "monitored_tables": len(quality),
                "monitoring_percent": round(len(quality) * 100 / table_count, 2),
                "active_checks": len(active),
                "checks_per_monitored_table": round(len(active) / len(quality), 2),
                "severity": dict(Counter(check.severity for check in active)),
                "current_outcomes": {
                    field.removesuffix("_checks"): sum(
                        getattr(state, field) for state in quality
                    )
                    for field in (
                        "passed_checks",
                        "warned_checks",
                        "failed_checks",
                        "error_checks",
                        "missing_checks",
                    )
                },
                "rag": {
                    color: rag[color] for color in ("green", "amber", "red", "unknown")
                },
                "average_known_score": str(round(sum(scores) / len(scores), 2))
                if scores
                else None,
                "average_evidence_coverage": str(
                    round(sum(state.coverage for state in quality) / len(quality), 2)
                ),
                "executions": executions,
                "assessment_snapshots": counts["assessments"],
            }
        )
    return {
        "domains": summaries,
        "created": {},
        "reference_time": now.isoformat(),
        "totals": {
            **_counts(db, [plan.asset.id for plan in plans]),
            "monitored_tables": len(plans),
        },
        "examples": [
            {
                "asset_id": plan.asset.id,
                "table": plan.asset.name,
                "domain": plan.domain_name,
                "scenario": plan.scenario,
                "rag": states[plan.asset.id].rag_status,
                "score": str(states[plan.asset.id].score),
                "coverage": str(states[plan.asset.id].coverage),
            }
            for plan in plans
        ],
    }


def _validate_current(
    db: Session, plans: list[TablePlan], states: dict[int, QualityState]
) -> None:
    """Fail the transaction if persisted snapshots diverge from production evidence."""
    assessments = list(
        db.scalars(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id.in_(states),
                DataQualityAssessment.record_status == "current",
            )
        )
    )
    if len(assessments) != len(plans):
        raise RuntimeError(
            "Every monitored table must have exactly one current assessment."
        )
    for assessment in assessments:
        state = states[assessment.asset_id]
        if any(
            getattr(assessment, field) != getattr(state, field)
            for field in (
                "score",
                "coverage",
                "rag_status",
                "total_checks",
                "passed_checks",
                "warned_checks",
                "failed_checks",
                "error_checks",
                "missing_checks",
                "evidence_hash",
            )
        ):
            raise RuntimeError(
                f"Assessment does not match evidence for Asset {assessment.asset_id}."
            )
    if {state.rag_status for state in states.values()} != {
        "green",
        "amber",
        "red",
        "unknown",
    }:
        raise RuntimeError(
            "The demo must represent all four production quality states."
        )


def seed(db: Session, *, reference_time: datetime | None = None) -> SeedReport:
    """Append chronological evidence atomically, retaining stable same-day reruns."""
    now = reference_time or datetime.now(UTC)
    now = now.astimezone(UTC).replace(tzinfo=None) if now.tzinfo else now
    if now > datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=5):
        raise ValueError("The quality reference time cannot be in the future.")
    end = datetime.combine(now.date(), time.min)
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        plans, assets_by_domain = _plan(db)
        ids = [plan.asset.id for plan in plans]
        before = _counts(db, ids)
        checks_by_asset = _ensure_checks(db, plans)
        existing = list(
            db.scalars(
                select(DataQualityExecution)
                .where(
                    DataQualityExecution.provider == PROVIDER,
                    DataQualityExecution.external_instance == INSTANCE,
                )
                .order_by(DataQualityExecution.started_at)
            )
        )
        start = existing[0].started_at if existing else end - timedelta(days=89)
        if existing and existing[-1].started_at > end:
            raise ValueError("Reference time precedes existing demo history.")
        last_by_asset: dict[int, datetime] = {}
        for asset_id, executed_at in db.execute(
            select(DataQualityCheck.asset_id, func.max(DataQualityResult.executed_at))
            .join(DataQualityResult, DataQualityResult.check_id == DataQualityCheck.id)
            .where(DataQualityCheck.asset_id.in_(ids))
            .group_by(DataQualityCheck.asset_id)
        ):
            last_by_asset[asset_id] = executed_at
        existing_ids = {row.external_execution_id for row in existing}
        # A fixed initial calendar is extended only forwards on later-date reruns.
        times = [
            (start + timedelta(days=offset), step)
            for step, offset in enumerate(HISTORY_OFFSETS)
        ]
        if end > times[-1][0]:
            times.extend(
                (start + timedelta(days=day), 9)
                for day in range(96, (end - start).days + 1, 7)
            )
            if times[-1][0] != end:
                times.append((end, 9))
        for at, step in times:
            if at > end:
                continue
            changed_ids = []
            for plan in plans:
                profile = DOMAIN_DQ_PROFILES[plan.domain_key]
                if step not in profile.history_steps:
                    continue
                qualified_name = plan.asset.external_qualified_name
                if qualified_name is None:
                    raise RuntimeError(
                        f"Table {plan.asset.name!r} has no stable identity."
                    )
                execution_id = f"domain-dq-v1:{plan.source_code}:{sha256(qualified_name.encode()).hexdigest()[:20]}:{at:%Y%m%d}"
                if execution_id in existing_ids:
                    continue
                if last_by_asset.get(plan.asset.id, datetime.min) >= at:
                    # Missing evidence scenarios intentionally skip some planned executions.
                    continue
                rows = [
                    _result(check, spec, plan.scenario, step, index, at)
                    for index, (check, spec) in enumerate(
                        zip(checks_by_asset[plan.asset.id], plan.rules, strict=True)
                    )
                    if spec.status != "active"
                    or has_evidence(
                        plan.scenario,
                        step,
                        index,
                        sum(rule.status == "active" for rule in plan.rules),
                    )
                ]
                if not rows:
                    continue
                status = "completed"
                if step == 9 and plan.scenario == "execution_error":
                    status = "failed"
                elif step == 9 and plan.scenario == "cancelled":
                    status = "cancelled"
                create_seed_execution(
                    db,
                    DataQualityExecutionCreate(
                        provider=PROVIDER,
                        external_instance=INSTANCE,
                        external_execution_id=execution_id,
                        execution_status=status,
                        started_at=at,
                        completed_at=at,
                        error_message="Synthetic demo: observation interrupted."
                        if status != "completed"
                        else None,
                        results=rows,
                    ),
                )
                changed_ids.append(plan.asset.id)
            if changed_ids:
                recalculate_asset_assessments(db, changed_ids, commit=False, now=at)
        recalculate_asset_assessments(db, ids, commit=False, now=now)
        states = load_asset_qualities(db, ids, now)
        _validate_current(db, plans, states)
        summary = _summary(db, plans, assets_by_domain, now)
        after = _counts(db, ids)
        summary["created"] = {name: after[name] - before[name] for name in before}
        summary["reference_time"] = now.isoformat()
    return summary


def main() -> None:
    """Require explicit non-production database acknowledgement before writing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--reference-time", type=datetime.fromisoformat)
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Domain quality demo seeds cannot run in production.")
    if not engine.url.database or args.database_name != engine.url.database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {engine.url.database!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        summary = seed(db, reference_time=args.reference_time)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
