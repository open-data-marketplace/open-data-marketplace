"""Bounded exact completeness reads from accepted individual enumeration receipts."""

from collections.abc import Iterable
from hashlib import md5

from pydantic import TypeAdapter
from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveryEnumeration
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)


def compact(run: SourceSystemSyncRun) -> bool:
    # Historical runs without an explicit snapshot retain their existing evidence contract.
    return (run.performance_settings or {}).get("compact_progress") is True and (
        run.scope_json or {}
    ).get("unity_discovery_mode") == "staged"


def for_locators(
    db: Session, run: SourceSystemSyncRun, locators: Iterable[str]
) -> list[DiscoveryEnumeration]:
    # Only exact target ancestors can affect the existing most-specific coverage rules.
    marker = (run.scope_json or {}).get("enumeration_storage")
    if marker is None:
        if compact(run):
            raise ConnectorDiscoveryError()
        return TypeAdapter(list[DiscoveryEnumeration]).validate_python(
            (run.scope_json or {}).get("enumerations", [])
        )
    if (
        not isinstance(marker, dict)
        or marker.get("version") != 1
        or not isinstance(marker.get("epoch"), int)
        or not isinstance(marker.get("input_hash"), str)
    ):
        raise ConnectorDiscoveryError()
    state = db.get(StagedDiscovery, run.id)
    if state is not None:
        if state.epoch != marker["epoch"] or state.input_hash != marker["input_hash"]:
            raise ConnectorDiscoveryError()
    else:
        # Retention leaves an exact generation-qualified completion proof, not just a terminal status.
        proof = (run.scope_json or {}).get("unity_finalization_receipt")
        if (
            not isinstance(proof, dict)
            or proof.get("epoch") != marker["epoch"]
            or proof.get("input_hash") != marker["input_hash"]
            or proof.get("run_id") != run.id
            or proof.get("generation") != run.execution_generation
            or proof.get("required_complete") is not True
        ):
            raise ConnectorDiscoveryError()
    ancestors: set[str] = set()
    for locator in locators:
        parts = locator.split("/")
        ancestors.update("/".join(parts[:i]) for i in range(4, len(parts) + 1))
    names = sorted(ancestors)
    result: list[DiscoveryEnumeration] = []
    seen: set[str] = set()
    target = literal_column("payload #>> '{enumeration,container_identity}'")
    # Limits guard malformed/hot receipt groups; overflow fails explicitly rather than certifying partial evidence.
    for start in range(0, max(len(names), 1), 128):
        portion = names[start : start + 128]
        rows = db.scalars(
            select(StagedFinalizationReceipt.payload)
            .where(
                # Match the dedicated point-lookup expression, preventing a stale run-only prefix estimate.
                literal_column("run_id + 0") == run.id,
                StagedFinalizationReceipt.epoch == marker["epoch"],
                literal_column("stage") == literal_column("'application_enumeration'"),
                StagedFinalizationReceipt.done.is_(True),
                or_(
                    func.md5(target).is_(None) & target.is_(None),
                    func.md5(target).in_([md5(n.encode()).hexdigest() for n in portion])
                    & target.collate("C").in_(portion),
                ),
            )
            .order_by(StagedFinalizationReceipt.id)
            .limit((len(portion) + 1) * 16 + 1)
        ).all()
        if len(rows) > (len(portion) + 1) * 16:
            raise ConnectorDiscoveryError()
        from app.source_systems.telemetry import coordination_metric

        coordination_metric("enumeration_evidence_reads")
        coordination_metric("enumeration_evidence_rows", len(rows))
        for payload in rows:
            if (
                payload.get("version") != 1
                or payload.get("input_hash") != marker["input_hash"]
            ):
                raise ConnectorDiscoveryError()
            evidence = DiscoveryEnumeration.model_validate(payload.get("enumeration"))
            key = evidence.model_dump_json()
            if key not in seen:
                seen.add(key)
                result.append(evidence)
    # Absence cannot activate legacy adapters' global-success fallback.
    return result or [
        DiscoveryEnumeration(
            container_identity=None, asset_type_codes=(), status="incomplete"
        )
    ]
