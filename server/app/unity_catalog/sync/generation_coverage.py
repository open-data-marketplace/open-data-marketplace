"""Publication readiness never treats an older flag as proof of an unsettled staged generation."""

from pydantic import JsonValue
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedDiscovery


def completion_receipt(
    run: SourceSystemSyncRun, state: StagedDiscovery
) -> dict[str, JsonValue]:
    # Retention removes bulky staging, never the durable proof that this exact parent generation completed required work.
    checkpoint = state.finalization or {}
    return {
        "version": 1,
        "run_id": run.id,
        "generation": run.execution_generation,
        "epoch": state.epoch,
        "input_hash": state.input_hash,
        "finalization_version": checkpoint.get("version", 0),
        "required_complete": not checkpoint
        or checkpoint.get("required_complete") is True,
    }


def _retained_complete(value: object, run_id: int, generation: int) -> bool:
    # Unknown, malformed or stale receipts remain conservative; a later active parent always takes precedence.
    if not isinstance(value, dict):
        return False
    if any(
        type(value.get(key)) is not int
        for key in ("version", "run_id", "generation", "epoch", "finalization_version")
    ):
        return False
    return (
        value["version"] == 1
        and value["run_id"] == run_id
        and value["generation"] == generation
        and value["epoch"] > 0
        and value["finalization_version"] in {0, 1}
        and value.get("required_complete") is True
    )


def finalization_pending(db: Session, source_id: int, *, lock: bool = False) -> bool:
    # Publication serializes with the source writer; advisory readers may observe readiness without locking.
    if lock:
        db.scalar(
            select(SourceSystem.id)
            .where(SourceSystem.id == source_id)
            .with_for_update()
        )
    row = (
        db.execute(
            text("""SELECT r.id,r.status,r.execution_generation,r.scope_json->'unity_finalization_receipt' retained_completion,d.phase,d.finalization,
       (SELECT max(newer.id) FROM source_system_sync_run newer
         WHERE newer.source_system_id=r.source_system_id AND newer.job_kind='sync'
          AND newer.status IN ('succeeded','partially_succeeded')) later_complete
      FROM source_system_sync_run r LEFT JOIN source_staged_discovery d ON d.run_id=r.id
      WHERE r.source_system_id=:source AND r.job_kind='sync'
       AND (r.scope_json->>'unity_discovery_mode'='staged' OR d.run_id IS NOT NULL)
      ORDER BY r.id DESC LIMIT 1"""),
            {"source": source_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return False
    if row["later_complete"] is not None and row["later_complete"] > row["id"]:
        # A subsequent completed legacy scan can supply new per-table evidence under the ordinary validators.
        return False
    if row["phase"] is None:
        # A compact correctness receipt survives staging GC; UI progress is not used as execution authority.
        return row["status"] not in {
            "succeeded",
            "partially_succeeded",
        } or not _retained_complete(
            row["retained_completion"], row["id"], row["execution_generation"]
        )
    checkpoint = row["finalization"] or {}
    return (
        row["status"] not in {"succeeded", "partially_succeeded"}
        or row["phase"] != "finished"
        or bool(checkpoint)
        and checkpoint.get("required_complete") is not True
    )
