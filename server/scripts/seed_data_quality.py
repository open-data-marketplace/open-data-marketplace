"""Seed reproducible Data Quality history for the existing physical demo Assets.

Run after both the reference Data Product seed and Unity Catalog metadata seed:

    uv run --no-sync python -m scripts.seed_data_quality \
        --development-database marketplace \
        --source-system-code marketplace --confirm
"""

from __future__ import annotations

import argparse
import hashlib
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
    DataQualityResultOutcome,
)
from app.data_quality.schemas import (
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.data_quality.scoring import POLICY_VERSION, recalculate_asset_assessments
from app.data_quality.service import create_seed_execution
from app.source_systems.model import SourceSystem
from scripts.seed_unity_catalog_demo import SOURCE_CODE as UNITY_SOURCE_CODE

PROVIDER = "marketplace-demo"
EXTERNAL_INSTANCE = "marketplace-data-quality-demo-v1"
CHECK_ID_PREFIX = "dq-demo-v1:"
EXECUTION_ID_PREFIX = "dq-demo-v1:"
HISTORY_DAYS = 90
ASSET_COVERAGE = Decimal("0.60")
PHYSICAL_ASSET_TYPES = ("table", "view", "file")
PERCENT_THRESHOLDS = {
    "completeness": Decimal("99.00"),
    "uniqueness": Decimal("99.90"),
    "validity": Decimal("98.00"),
    "accuracy": Decimal("99.00"),
    "consistency": Decimal("99.00"),
    "integrity": Decimal("99.00"),
    "volume": Decimal("98.00"),
}
SCENARIOS = (
    "healthy",
    "degrading",
    "incident_recovery",
    "persistent_warning",
    "improving",
    "intermittent",
    "missing_coverage",
    "technical_errors",
)


@dataclass(frozen=True)
class CheckSpec:
    key: str
    name: str
    dimension: str
    column_name: str | None
    definition: str
    severity: str
    weight: Decimal
    freshness_interval_hours: int
    never_execute: bool = False


@dataclass(frozen=True)
class SeedSummary:
    eligible_assets: int
    selected_assets: int
    created_checks: int
    existing_checks: int
    created_executions: int
    created_results: int
    created_assessments: int
    scenarios: tuple[tuple[str, int], ...]
    total_checks: int
    total_executions: int
    total_results: int
    total_assessments: int
    current_rag_distribution: tuple[tuple[str, int], ...]
    source_quality_coverage: tuple[tuple[str, int, int, Decimal], ...]
    domain_quality_coverage: tuple[tuple[str, int, int, Decimal], ...]
    products_with_indicators: int


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _digest(value: str, length: int = 12) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def _demo_execution_id(source_code: str, run_date: date) -> str:
    return f"{EXECUTION_ID_PREFIX}{source_code}:{run_date:%Y%m%d}"


def _existing_demo_executions(
    db: Session, source_code: str
) -> list[DataQualityExecution]:
    prefix = f"{EXECUTION_ID_PREFIX}{source_code}:"
    return list(
        db.scalars(
            select(DataQualityExecution)
            .where(
                DataQualityExecution.provider == PROVIDER,
                DataQualityExecution.external_instance_key == EXTERNAL_INSTANCE,
                DataQualityExecution.external_execution_id.startswith(
                    prefix, autoescape=True
                ),
            )
            .order_by(DataQualityExecution.started_at, DataQualityExecution.id)
        )
    )


def _physical_assets(db: Session, source_codes: tuple[str, str]) -> list[Asset]:
    source_rows = list(
        db.scalars(
            select(SourceSystem)
            .where(SourceSystem.code.in_(source_codes))
            .order_by(SourceSystem.code)
        )
    )
    if len(source_rows) != len(set(source_codes)):
        found = {source.code for source in source_rows}
        missing = sorted(set(source_codes) - found)
        raise RuntimeError(f"Required existing Source Systems are missing: {missing}")
    if UNITY_SOURCE_CODE not in {source.code for source in source_rows}:
        raise RuntimeError(
            f"Run the Unity Catalog seed first; Source System "
            f"{UNITY_SOURCE_CODE!r} is required."
        )
    source_ids = [source.id for source in source_rows]
    assets = list(
        db.scalars(
            select(Asset)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
            .where(
                Asset.source_system_id.in_(source_ids),
                AssetType.code.in_(PHYSICAL_ASSET_TYPES),
                Asset.status == "active",
            )
            .order_by(SourceSystem.code, Asset.external_qualified_name, Asset.id)
        )
    )
    sources_with_assets = {asset.source_system_id for asset in assets}
    if any(source_id not in sources_with_assets for source_id in source_ids):
        raise RuntimeError(
            "Both selected Source Systems must contain active physical table, view "
            "or file Assets before the Data Quality demo can run."
        )
    return assets


def _column_names(db: Session, assets: list[Asset]) -> dict[int, list[str]]:
    if not assets:
        return {}
    rows = db.execute(
        select(AssetRelationship.source_asset_id, Asset.name)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(Asset, Asset.id == AssetRelationship.target_asset_id)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .where(
            AssetRelationship.source_asset_id.in_([item.id for item in assets]),
            AssetRelationshipType.code == "contains",
            AssetType.code == "column",
        )
        .order_by(AssetRelationship.source_asset_id, AssetRelationship.id)
    )
    columns: dict[int, list[str]] = defaultdict(list)
    for asset_id, name in rows:
        columns[asset_id].append(name)
    return columns


def _product_asset_ids(db: Session, assets: list[Asset]) -> set[int]:
    if not assets:
        return set()
    return set(
        db.scalars(
            select(DataProductAsset.asset_id)
            .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
            .where(
                DataProductAsset.asset_id.in_([asset.id for asset in assets]),
                DataProduct.status.in_(("published", "build")),
            )
        )
    )


def _select_demo_assets(
    assets: list[Asset], product_asset_ids: set[int]
) -> list[Asset]:
    by_source: dict[str, list[Asset]] = defaultdict(list)
    for asset in assets:
        if asset.source_system is not None:
            by_source[asset.source_system.code].append(asset)

    selected: list[Asset] = []
    for source_code, source_assets in sorted(by_source.items()):
        target_count = max(1, math.ceil(Decimal(len(source_assets)) * ASSET_COVERAGE))
        linked = [asset for asset in source_assets if asset.id in product_asset_ids]
        remainder = [
            asset for asset in source_assets if asset.id not in product_asset_ids
        ]
        remainder.sort(
            key=lambda asset: (
                _digest(
                    asset.external_qualified_name
                    or asset.external_id
                    or f"{source_code}:{asset.id}",
                ),
                asset.id,
            )
        )
        selected.extend([*linked, *remainder[: max(0, target_count - len(linked))]])
    return sorted(
        selected,
        key=lambda asset: (
            asset.source_system.code if asset.source_system else "",
            asset.external_qualified_name or asset.external_id or asset.name,
            asset.id,
        ),
    )


def _check_specs(
    asset: Asset, column_names: list[str], *, product_linked: bool
) -> list[CheckSpec]:
    asset_label = asset.display_name or asset.name
    names = {name.casefold(): name for name in column_names}
    freshness = 72 if product_linked else 240
    specs: list[CheckSpec] = []

    identifier = next(
        (
            names[candidate]
            for candidate in (
                "customer_id",
                "transaction_id",
                "claim_id",
                "policy_id",
                "account_id",
                "contact_id",
                "lead_id",
                "id",
            )
            if candidate in names
        ),
        None,
    )
    if identifier is None:
        identifier = next(
            (
                name
                for name in column_names
                if name.casefold().endswith(("_id", "_key", "_number"))
            ),
            None,
        )
    if identifier is not None:
        critical_key = any(
            term in f"{asset_label} {identifier}".casefold()
            for term in ("customer", "transaction", "claim", "policy", "journal")
        )
        completeness_severity = "critical" if critical_key else "high"
        specs.extend(
            (
                CheckSpec(
                    key=f"completeness:{identifier.casefold()}",
                    name=f"{identifier.replace('_', ' ').title()} completeness",
                    dimension="completeness",
                    column_name=identifier,
                    definition=(
                        f"At least 99% of {asset_label} rows must contain "
                        f"{identifier}; this protects reliable record identification."
                    ),
                    severity=completeness_severity,
                    weight=Decimal("2.00") if critical_key else Decimal("1.50"),
                    freshness_interval_hours=freshness,
                ),
                CheckSpec(
                    key=f"uniqueness:{identifier.casefold()}",
                    name=f"{identifier.replace('_', ' ').title()} uniqueness",
                    dimension="uniqueness",
                    column_name=identifier,
                    definition=(
                        f"At least 99.9% of {identifier} values in {asset_label} "
                        "must be unique."
                    ),
                    severity="high",
                    weight=Decimal("1.50"),
                    freshness_interval_hours=freshness,
                ),
            )
        )

    specialized = (
        ("email_address", "validity", "Email address format validity"),
        ("country_code", "validity", "Country code validity"),
        ("estimated_value", "accuracy", "Financial amount validity"),
        ("weighted_value", "accuracy", "Weighted amount validity"),
        ("budget_amount", "accuracy", "Budget amount validity"),
        ("interaction_count", "accuracy", "Interaction count validity"),
        ("valid_to", "consistency", "Validity period consistency"),
        ("end_date", "consistency", "Date range consistency"),
        ("processed_at", "completeness", "Processing timestamp completeness"),
        ("activity_timestamp", "completeness", "Activity timestamp completeness"),
        ("updated_at", "completeness", "Source update timestamp completeness"),
    )
    for candidate, dimension, title in specialized:
        actual_name = names.get(candidate)
        if actual_name is None or actual_name == identifier:
            continue
        threshold = PERCENT_THRESHOLDS[dimension]
        specs.append(
            CheckSpec(
                key=f"{dimension}:{actual_name.casefold()}",
                name=title,
                dimension=dimension,
                column_name=actual_name,
                definition=(
                    f"At least {threshold}% of {asset_label} records must satisfy "
                    f"the {title.lower()} rule for {actual_name}."
                ),
                severity="medium" if dimension == "validity" else "high",
                weight=Decimal("1.00") if dimension == "validity" else Decimal("1.50"),
                freshness_interval_hours=freshness,
            )
        )
        break

    if not specs:
        field = next(iter(column_names), None)
        specs.append(
            CheckSpec(
                key=f"completeness:{(field or 'dataset').casefold()}",
                name=(
                    f"{field.replace('_', ' ').title()} completeness"
                    if field
                    else f"{asset_label} non-empty refresh coverage"
                ),
                dimension="completeness" if field else "volume",
                column_name=field,
                definition=(
                    f"At least 99% of {asset_label} records must contain {field}."
                    if field
                    else f"At least 98% of scheduled refreshes for {asset_label} "
                    "must contain records."
                ),
                severity="medium" if field else "low",
                weight=Decimal("1.00") if field else Decimal("0.50"),
                freshness_interval_hours=freshness,
            )
        )

    scenario = _scenario_for(asset)
    if len(specs) == 1 and scenario == "missing_coverage":
        specs[0] = replace(specs[0], never_execute=True)
    elif scenario == "missing_coverage":
        specs[-1] = replace(specs[-1], never_execute=True)
    return specs[:3]


def _scenario_for(asset: Asset) -> str:
    path = (asset.external_qualified_name or asset.name).casefold()
    if "silver_crm/customers" in path or "dim_customer" in path:
        return "healthy"
    if "bronze_crm/customers" in path:
        return "degrading"
    if "silver_crm/contacts" in path:
        return "incident_recovery"
    if "customer_preferences" in path:
        return "persistent_warning"
    if "bronze_crm/leads" in path:
        return "improving"
    if "fact_campaign_interaction" in path:
        return "intermittent"
    if "bronze_crm/campaigns" in path:
        return "missing_coverage"
    if "opportunities" in path or "financial" in path:
        return "technical_errors"
    if any(term in path for term in ("reference", "calendar", "country")):
        return "healthy"
    if any(term in path for term in ("claim", "policy", "payment", "transaction")):
        return "incident_recovery"
    if any(term in path for term in ("account", "balance", "consent")):
        return "persistent_warning"
    if any(term in path for term in ("event", "activity", "interaction")):
        return "intermittent"
    return SCENARIOS[int(_digest(path, 2), 16) % len(SCENARIOS)]


def _seed_check_id(asset: Asset, spec: CheckSpec) -> str:
    identity = (
        asset.external_qualified_name
        or asset.external_id
        or f"{asset.source_system_id}:{asset.id}"
    )
    return f"{CHECK_ID_PREFIX}{_digest(f'{identity}:{spec.key}', 48)}"


def _ensure_checks(
    db: Session,
    assets: list[Asset],
    columns_by_asset: dict[int, list[str]],
    product_asset_ids: set[int],
) -> tuple[dict[int, list[tuple[DataQualityCheck, CheckSpec]]], int, int]:
    by_asset: dict[int, list[tuple[DataQualityCheck, CheckSpec]]] = {}
    created = existing = 0
    for asset in assets:
        specs = _check_specs(
            asset,
            columns_by_asset.get(asset.id, []),
            product_linked=asset.id in product_asset_ids,
        )
        for spec in specs:
            identity = _seed_check_id(asset, spec)
            check = db.scalar(
                select(DataQualityCheck).where(
                    DataQualityCheck.asset_id == asset.id,
                    DataQualityCheck.provider == PROVIDER,
                    DataQualityCheck.external_instance_key == EXTERNAL_INSTANCE,
                    DataQualityCheck.external_check_id == identity,
                )
            )
            if check is None:
                check = DataQualityCheck(
                    asset_id=asset.id,
                    name=spec.name,
                    description=spec.definition,
                    check_type=spec.dimension,
                    provider=PROVIDER,
                    external_instance=EXTERNAL_INSTANCE,
                    external_check_id=identity,
                    definition=spec.definition,
                    severity=spec.severity,
                    weight=spec.weight,
                    freshness_interval_hours=spec.freshness_interval_hours,
                    status="active",
                )
                db.add(check)
                db.flush()
                created += 1
            else:
                existing += 1
            by_asset.setdefault(asset.id, []).append((check, spec))
    return by_asset, created, existing


def _quality_outcome(scenario: str, offset: int) -> DataQualityResultOutcome:
    if scenario == "healthy":
        return "pass"
    if scenario == "degrading":
        return "pass" if offset < 21 else "warn" if offset < 48 else "fail"
    if scenario == "incident_recovery":
        return "fail" if 25 <= offset < 40 else "warn" if 40 <= offset < 55 else "pass"
    if scenario == "persistent_warning":
        return "warn"
    if scenario == "improving":
        return "fail" if offset < 20 else "warn" if offset < 48 else "pass"
    if scenario == "intermittent":
        return "warn" if offset % 3 == 0 else "pass"
    if scenario == "technical_errors":
        return "error" if offset % 19 == 0 else "pass"
    return "pass"


def _measurement(outcome: str, spec: CheckSpec) -> Decimal | None:
    if outcome == "error":
        return None
    threshold = PERCENT_THRESHOLDS.get(spec.dimension, Decimal("99.00"))
    if outcome == "pass":
        return min(Decimal("100.00"), threshold + Decimal("0.20"))
    if outcome == "warn":
        return max(Decimal("0.00"), threshold - Decimal("2.00"))
    return max(Decimal("0.00"), threshold - Decimal("7.00"))


def _rounded_average(values: list[Decimal]) -> Decimal:
    if not values:
        return Decimal("0.00")
    return (sum(values, Decimal("0")) / len(values)).quantize(Decimal("0.01"))


def _result_message(outcome: str, spec: CheckSpec) -> str:
    field = f" for {spec.column_name}" if spec.column_name else ""
    messages = {
        "pass": f"Observed values meet the configured {spec.dimension} threshold{field}.",
        "warn": f"Observed values are below the preferred {spec.dimension} level{field}.",
        "fail": f"Observed values breach the configured {spec.dimension} threshold{field}.",
        "error": "The validator could not obtain a reliable measurement for this run.",
    }
    return messages[outcome]


def _execution_payload(
    source_code: str,
    run_date: date,
    run_at: datetime,
    offset: int,
    checks_by_asset: dict[int, list[tuple[DataQualityCheck, CheckSpec]]],
    selected_assets: list[Asset],
    product_asset_ids: set[int],
    completed_at: datetime,
) -> DataQualityExecutionCreate | None:
    source_assets = [
        asset
        for asset in selected_assets
        if asset.source_system is not None and asset.source_system.code == source_code
    ]
    results: list[DataQualityResultInput] = []
    has_technical_failure = offset > 0 and offset % 37 == 0
    for asset in source_assets:
        profile = _scenario_for(asset)
        rules = checks_by_asset[asset.id]
        for check, spec in rules:
            if spec.never_execute:
                continue
            cadence = 1 if asset.id in product_asset_ids else 7
            if offset % cadence != 0:
                continue
            rule_hash = int(_digest(check.external_check_id or "", 4), 16)
            if profile == "intermittent" and (offset + rule_hash) % 14 == 7:
                continue

            outcome: DataQualityResultOutcome = (
                "error"
                if has_technical_failure
                else _quality_outcome(profile, offset + rule_hash % 5)
            )
            measured = _measurement(outcome, spec)
            threshold = PERCENT_THRESHOLDS.get(spec.dimension, Decimal("99.00"))
            results.append(
                DataQualityResultInput(
                    check_id=check.id,
                    outcome=outcome,
                    measured_value=measured,
                    measured_value_json=(
                        {
                            "column": spec.column_name,
                            "unit": "percent",
                            "observed": float(measured)
                            if measured is not None
                            else None,
                        }
                    ),
                    threshold_json={
                        "pass_at_least": float(threshold),
                        "warn_at_least": float(
                            max(Decimal("0.00"), threshold - Decimal("5.00"))
                        ),
                        "unit": "percent",
                    },
                    message=_result_message(outcome, spec),
                    executed_at=completed_at,
                )
            )
    if not results:
        return None
    return DataQualityExecutionCreate(
        provider=PROVIDER,
        external_instance=EXTERNAL_INSTANCE,
        external_execution_id=_demo_execution_id(source_code, run_date),
        execution_status="failed" if has_technical_failure else "completed",
        started_at=run_at,
        completed_at=completed_at,
        error_message=(
            "The demo source was temporarily unavailable during this scheduled run."
            if has_technical_failure
            else None
        ),
        results=results,
    )


def _seed_date_range(
    db: Session, source_codes: tuple[str, str], end_date: date
) -> dict[str, tuple[date, date]]:
    ranges: dict[str, tuple[date, date]] = {}
    for code in source_codes:
        existing = _existing_demo_executions(db, code)
        if existing:
            ranges[code] = (
                existing[0].started_at.date(),
                existing[-1].started_at.date(),
            )
        else:
            first_day = end_date - timedelta(days=HISTORY_DAYS - 1)
            ranges[code] = (first_day, first_day - timedelta(days=1))
    return ranges


def seed_data_quality(
    db: Session,
    source_system_code: str,
    *,
    reference_time: datetime,
) -> SeedSummary:
    """Create missing checks and append deterministic 90-day history for two sources."""
    reference_time = _utc_naive(reference_time)
    if reference_time > datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=5):
        raise ValueError("The Data Quality reference time cannot be in the future.")
    if source_system_code == UNITY_SOURCE_CODE:
        raise ValueError("The configured source code must differ from the Unity demo.")

    bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
    source_codes = (UNITY_SOURCE_CODE, source_system_code)
    assets = _physical_assets(db, source_codes)
    if not assets:
        raise RuntimeError(
            "The selected Source Systems have no eligible physical Assets."
        )
    product_asset_ids = _product_asset_ids(db, assets)
    selected_assets = _select_demo_assets(assets, product_asset_ids)
    if not selected_assets:
        raise RuntimeError("No physical Assets were selected for Data Quality checks.")
    columns_by_asset = _column_names(db, selected_assets)
    start_count = db.scalar(select(func.count(DataQualityCheck.id))) or 0
    checks_by_asset, created_checks, existing_checks = _ensure_checks(
        db, selected_assets, columns_by_asset, product_asset_ids
    )
    db.flush()
    check_count = sum(len(items) for items in checks_by_asset.values())
    if (
        check_count
        != (db.scalar(select(func.count(DataQualityCheck.id))) or 0)
        - start_count
        + existing_checks
    ):
        raise RuntimeError("The Data Quality seed check identities are inconsistent.")

    end_date = reference_time.date()
    date_ranges = _seed_date_range(db, source_codes, end_date)
    results_created = executions_created = assessments_created = 0
    scenario_counts = Counter(_scenario_for(asset) for asset in selected_assets)
    selected_ids = [asset.id for asset in selected_assets]
    for source_code in source_codes:
        first_day, last_day = date_ranges[source_code]
        source_asset_ids = [
            asset.id
            for asset in selected_assets
            if asset.source_system is not None
            and asset.source_system.code == source_code
        ]
        if last_day > end_date:
            raise ValueError(
                f"Reference time precedes existing {source_code!r} demo history."
            )
        for offset in range((end_date - first_day).days + 1):
            run_date = first_day + timedelta(days=offset)
            if run_date <= last_day:
                continue
            run_at = datetime.combine(run_date, time(hour=6))
            if run_date == end_date:
                run_at = min(run_at, reference_time)
            completed_at = min(run_at + timedelta(minutes=5), reference_time)
            payload = _execution_payload(
                source_code,
                run_date,
                run_at,
                (run_date - first_day).days,
                checks_by_asset,
                selected_assets,
                product_asset_ids,
                completed_at,
            )
            if payload is not None:
                create_seed_execution(db, payload)
                executions_created += 1
                results_created += len(payload.results)
            is_snapshot_day = offset % 7 == 0 or run_date == end_date
            if is_snapshot_day and source_asset_ids:
                before = (
                    db.scalar(
                        select(func.count(DataQualityAssessment.id)).where(
                            DataQualityAssessment.asset_id.in_(source_asset_ids)
                        )
                    )
                    or 0
                )
                assessment_time = min(
                    reference_time,
                    datetime.combine(run_date, time(hour=23, minute=59)),
                )
                recalculate_asset_assessments(
                    db, source_asset_ids, commit=False, now=assessment_time
                )
                after = (
                    db.scalar(
                        select(func.count(DataQualityAssessment.id)).where(
                            DataQualityAssessment.asset_id.in_(source_asset_ids)
                        )
                    )
                    or 0
                )
                assessments_created += after - before

        # Reruns on the same cutoff preserve history and refresh only the current snapshot.
        if last_day >= end_date and source_asset_ids:
            before = (
                db.scalar(
                    select(func.count(DataQualityAssessment.id)).where(
                        DataQualityAssessment.asset_id.in_(source_asset_ids)
                    )
                )
                or 0
            )
            recalculate_asset_assessments(
                db, source_asset_ids, commit=False, now=reference_time
            )
            after = (
                db.scalar(
                    select(func.count(DataQualityAssessment.id)).where(
                        DataQualityAssessment.asset_id.in_(source_asset_ids)
                    )
                )
                or 0
            )
            assessments_created += after - before

    current_assessments = {
        assessment.asset_id: assessment
        for assessment in db.scalars(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id.in_(selected_ids),
                DataQualityAssessment.record_status == "current",
            )
        )
    }
    rag_distribution = Counter(
        current_assessments[asset_id].rag_status
        if asset_id in current_assessments
        else "unknown"
        for asset_id in selected_ids
    )
    source_groups: dict[str, list[Asset]] = defaultdict(list)
    domain_groups: dict[str, list[Asset]] = defaultdict(list)
    for asset in selected_assets:
        source = asset.source_system
        if source is None:
            continue
        source_groups[source.code].append(asset)
        domain_label = source.data_domain.name if source.data_domain else "Unassigned"
        domain_groups[domain_label].append(asset)

    def coverage_rows(
        groups: dict[str, list[Asset]],
    ) -> tuple[tuple[str, int, int, Decimal], ...]:
        rows: list[tuple[str, int, int, Decimal]] = []
        for name, group in sorted(groups.items()):
            coverages = [
                current_assessments[asset.id].coverage
                for asset in group
                if asset.id in current_assessments
            ]
            rows.append((name, len(group), len(coverages), _rounded_average(coverages)))
        return tuple(rows)

    total_checks = (
        db.scalar(
            select(func.count(DataQualityCheck.id)).where(
                DataQualityCheck.asset_id.in_(selected_ids),
                DataQualityCheck.provider == PROVIDER,
                DataQualityCheck.external_instance_key == EXTERNAL_INSTANCE,
            )
        )
        or 0
    )
    seeded_executions = [
        execution
        for source_code in source_codes
        for execution in _existing_demo_executions(db, source_code)
    ]
    execution_ids = [execution.id for execution in seeded_executions]
    total_results = (
        db.scalar(
            select(func.count(DataQualityResult.id)).where(
                DataQualityResult.execution_id.in_(execution_ids or [-1])
            )
        )
        or 0
    )
    total_assessments = (
        db.scalar(
            select(func.count(DataQualityAssessment.id)).where(
                DataQualityAssessment.asset_id.in_(selected_ids)
            )
        )
        or 0
    )
    products_with_indicators = (
        db.scalar(
            select(func.count(func.distinct(DataProductAsset.data_product_id)))
            .join(
                DataQualityAssessment,
                DataQualityAssessment.asset_id == DataProductAsset.asset_id,
            )
            .where(
                DataProductAsset.asset_id.in_(selected_ids),
                DataQualityAssessment.record_status == "current",
            )
        )
        or 0
    )
    return SeedSummary(
        eligible_assets=len(assets),
        selected_assets=len(selected_assets),
        created_checks=created_checks,
        existing_checks=existing_checks,
        created_executions=executions_created,
        created_results=results_created,
        created_assessments=assessments_created,
        scenarios=tuple(sorted(scenario_counts.items())),
        total_checks=total_checks,
        total_executions=len(seeded_executions),
        total_results=total_results,
        total_assessments=total_assessments,
        current_rag_distribution=tuple(sorted(rag_distribution.items())),
        source_quality_coverage=coverage_rows(source_groups),
        domain_quality_coverage=coverage_rows(domain_groups),
        products_with_indicators=products_with_indicators,
    )


def _parse_reference_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Use an ISO timestamp, for example 2026-10-27T18:00:00Z."
        ) from error
    return _utc_naive(parsed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="write the seed data")
    parser.add_argument(
        "--development-database",
        required=True,
        help="acknowledge the exact configured development/demo database",
    )
    parser.add_argument(
        "--source-system-code",
        required=True,
        help="existing configured source code used by the Data Product seed",
    )
    parser.add_argument(
        "--reference-time",
        type=_parse_reference_time,
        default=datetime.now(UTC).replace(tzinfo=None),
        help="UTC ISO timestamp anchoring the deterministic history; defaults to now",
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Data Quality demo seeds cannot run in production.")
    database_name = engine.url.database
    if not database_name or args.development_database != database_name:
        raise SystemExit("Development database acknowledgement does not match DB_NAME.")
    if not args.confirm:
        raise SystemExit(
            f"Would seed Data Quality in {database_name!r}. Re-run with --confirm."
        )

    with SessionLocal() as db, db.begin():
        summary = seed_data_quality(
            db,
            args.source_system_code,
            reference_time=args.reference_time,
        )
        print(
            f"Data Quality demo: {summary.selected_assets}/{summary.eligible_assets} "
            f"physical Assets selected; {summary.created_checks} checks created "
            f"({summary.existing_checks} preserved); {summary.created_executions} "
            f"executions and {summary.created_results} results added; "
            f"{summary.created_assessments} assessments added."
        )
        print(f"Scenario distribution: {dict(summary.scenarios)}")
        print(
            f"Current RAG distribution: {dict(summary.current_rag_distribution)}; "
            f"{summary.total_assessments} historical assessments, "
            f"{summary.total_checks} demo checks, {summary.total_executions} "
            f"executions and {summary.total_results} results using policy "
            f"{POLICY_VERSION}."
        )
        print(f"Coverage by Source System: {summary.source_quality_coverage}")
        print(
            f"Coverage by Data Domain: {summary.domain_quality_coverage}; "
            f"{summary.products_with_indicators} Data Products have quality indicators."
        )


if __name__ == "__main__":
    main()
