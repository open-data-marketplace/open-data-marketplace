"""Input-qualified receipts and bounded completion of provisional Unity comparison."""

from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.source_systems.telemetry import coordination_metric, current_scan
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)

if TYPE_CHECKING:
    from app.unity_catalog.sync.staging_store import StagingStore

ALGORITHM = 2
FACTS = (
    "metadata_changed",
    "attributes_changed",
    "renamed_or_moved",
    "provider_changed",
    "type_changed",
    "lifecycle_restoration",
    "fingerprint_initialized",
)


class Unit(BaseModel):
    # A receipt authorizes only one immutable discovery input and one comparison algorithm.
    version: int = ALGORITHM
    input_id: str
    epoch: int
    sequence: int = 0
    done: bool = False


class Missing(Unit):
    # Every checked candidate advances this source-ID prefix, including matched and policy-withheld rows.
    cursor: int = 0
    upper: int = 0
    checked: int = 0
    classified: int = 0


class Summary(Unit):
    # Fixed-size carries preserve distinct identities/categories and duplicate-target checks across unit boundaries.
    pass_name: Literal["observations", "changes", "targets", "complete"] = (
        "observations"
    )
    key: str = ""
    row_id: int = 0
    group_key: str = ""
    categories: list[str] = Field(default_factory=list)
    seen_facts: list[str] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    facts: dict[str, int] = Field(default_factory=lambda: {name: 0 for name in FACTS})
    identities: int = 0
    replay_observations: int = 0
    replay_max_id: int = 0
    observations: int = 0
    changes: int = 0
    missing: int = 0
    target: int = 0
    previous_target: int = 0


def _digest(value: object) -> str:
    # Reuse staging's deterministic encoding rather than introducing another receipt identity scheme.
    from app.unity_catalog.sync.staging_store import digest

    return digest(value)


def input_id(state: StagedDiscovery) -> str:
    # Ownership attempts can change during recovery; discovery input and algorithm semantics cannot.
    return _digest(
        [
            ALGORITHM,
            state.run_id,
            state.epoch,
            state.input_hash,
            state.validation.get("input_id"),
        ]
    )


def _key(unit: Unit) -> str:
    # A lost acknowledgement resolves from the committed input/sequence, never from a guessed retry count.
    return _digest([unit.input_id, unit.version, unit.sequence])


def load[T: Unit](
    db: Session, state: StagedDiscovery, name: str, kind: type[T]
) -> T | None:
    # Contradictory or version-mismatched durable evidence blocks comparison instead of silently restarting it.
    from app.unity_catalog.sync.comparison import ComparisonMismatch

    raw = state.comparison.get(name)
    if raw is None:
        return None
    unit = kind.model_validate(raw)
    receipt = db.scalar(
        select(StagedFinalizationReceipt).where(
            StagedFinalizationReceipt.run_id == state.run_id,
            StagedFinalizationReceipt.epoch == state.epoch,
            StagedFinalizationReceipt.stage == "comparison_" + name,
            StagedFinalizationReceipt.key == _key(unit),
        )
    )
    if (
        unit.version != ALGORITHM
        or unit.input_id != input_id(state)
        or unit.epoch != state.epoch
        or receipt is None
        or not receipt.done
        or receipt.payload.get("input_id") != unit.input_id
        or receipt.payload.get("version") != ALGORITHM
        or receipt.payload.get("sequence") != unit.sequence
        or receipt.payload.get("checkpoint_digest")
        != _digest(unit.model_dump(mode="json"))
    ):
        raise ComparisonMismatch()
    return unit


def save(db: Session, state: StagedDiscovery, name: str, unit: Unit) -> None:
    # The caller commits classifications, counters, receipt and checkpoint under the ordinary source execution fence.
    value = unit.model_dump(mode="json")
    db.add(
        StagedFinalizationReceipt(
            run_id=state.run_id,
            epoch=state.epoch,
            stage="comparison_" + name,
            key=_key(unit),
            done=True,
            payload={
                "input_id": unit.input_id,
                "version": ALGORITHM,
                "sequence": unit.sequence,
                "checkpoint_digest": _digest(value),
            },
        )
    )
    state.comparison = {**state.comparison, name: value}


@contextmanager
def measured(name: str) -> Iterator[None]:
    # Existing bounded numeric telemetry distinguishes work units and their transaction tails without per-Asset events.
    started = perf_counter()
    try:
        yield
    except BaseException:
        coordination_metric("comparison_" + name + "_failed_or_unknown_units")
        raise
    else:
        coordination_metric("comparison_" + name + "_units")
    finally:
        elapsed = perf_counter() - started
        coordination_metric("comparison_" + name + "_seconds", elapsed)
        measurement = current_scan.get()
        if measurement is not None:
            key = "max_comparison_" + name + "_seconds"
            measurement.coordination[key] = max(measurement.coordination[key], elapsed)


OBSERVATIONS = """
WITH chosen AS MATERIALIZED (
 SELECT id,identity_key FROM source_staged_observation
 WHERE run_id::bigint=:run AND epoch=:epoch AND (identity_key,id)>(:key COLLATE "C",:cursor)
 ORDER BY identity_key,id LIMIT :limit
)
SELECT o.id observation_id,o.identity_key,ch.* FROM chosen o
LEFT JOIN LATERAL (
 WITH point AS MATERIALIZED (
  SELECT id change_id,key,observation_id linked_observation,run_id claim_run,epoch claim_epoch,category,facts,matched_asset_id
  FROM source_staged_change WHERE observation_id+0=o.id AND observation_id IS NOT NULL
   AND key=('o:'||observation_id::text) COLLATE "C"
  LIMIT 1
 )
 SELECT * FROM point WHERE claim_run=:run AND claim_epoch=:epoch
) ch ON true ORDER BY o.identity_key,o.id,ch.change_id
"""

CHANGES = """
SELECT key,observation_id,matched_asset_id,category FROM source_staged_change
WHERE run_id=:run AND epoch=:epoch AND key>:key COLLATE "C" ORDER BY key LIMIT :limit
"""

TARGETS = """
SELECT matched_asset_id,id FROM source_staged_change
WHERE run_id+0=:run AND epoch=:epoch AND matched_asset_id IS NOT NULL
 AND observation_id IS NOT NULL AND category<>'withheld'
 AND (matched_asset_id,id)>(:target,:cursor)
ORDER BY matched_asset_id,id LIMIT :limit
"""


def summary_step(db: Session, state: StagedDiscovery, limit: int) -> Summary:
    # Compact ordered passes replace global aggregates; full unique change keys prevent fresh statistics choosing a run-wide probe.
    from app.unity_catalog.sync.comparison import CATEGORIES, ComparisonMismatch

    unit = load(db, state, "completion", Summary)
    if unit is None:
        unit = Summary(input_id=input_id(state), epoch=state.epoch)
    if unit.done:
        return unit
    params = {
        "run": state.run_id,
        "epoch": state.epoch,
        "key": unit.key,
        "cursor": unit.row_id,
        "target": unit.target,
        "limit": limit,
    }
    if unit.pass_name == "observations":
        rows = db.execute(text(OBSERVATIONS), params).mappings().all()
        previous_row = 0
        for row in rows:
            identifier = row["observation_id"]
            if (
                identifier == previous_row
                or row["change_id"] is None
                or row["key"] != "o:" + str(identifier)
                or row["category"] not in CATEGORIES
                or row["category"] == "potentially_missing"
            ):
                raise ComparisonMismatch()
            previous_row = identifier
            if unit.group_key != row["identity_key"]:
                unit.identities += 1
                unit.group_key = row["identity_key"]
                unit.categories, unit.seen_facts = [], []
            category = row["category"]
            if category not in unit.categories:
                unit.counts[category] = unit.counts.get(category, 0) + 1
                unit.categories.append(category)
            if category != "withheld":
                for fact in FACTS:
                    if fact not in unit.seen_facts and (
                        row["facts"].get(fact) is True
                        or row["facts"].get(fact) == "true"
                    ):
                        unit.facts[fact] += 1
                        unit.seen_facts.append(fact)
            unit.key, unit.row_id = row["identity_key"], identifier
            # Held claims remain comparison evidence but must never enter Asset replay.
            if row["facts"].get("selected_scope_held") is False:
                unit.replay_observations += 1
                unit.replay_max_id = max(unit.replay_max_id, identifier)
            elif row["facts"].get("selected_scope_held") is not True:
                raise ComparisonMismatch()
            unit.observations += 1
        if not rows:
            expected = state.validation.get("identity_rows")
            if expected is not None and unit.observations != expected:
                raise ComparisonMismatch()
            unit.pass_name, unit.key, unit.row_id = "changes", "", 0
    elif unit.pass_name == "changes":
        rows = db.execute(text(CHANGES), params).mappings().all()
        for row in rows:
            if row["observation_id"] is None:
                if (
                    row["category"] != "potentially_missing"
                    or row["matched_asset_id"] is None
                    or row["key"] != "a:" + str(row["matched_asset_id"])
                ):
                    raise ComparisonMismatch()
                unit.missing += 1
            elif row["key"] != "o:" + str(row["observation_id"]):
                raise ComparisonMismatch()
            unit.key = row["key"]
            unit.changes += 1
        if not rows:
            missing = load(db, state, "missing", Missing)
            if (
                unit.changes != unit.observations + unit.missing
                or missing is None
                or not missing.done
                or unit.missing != missing.classified
            ):
                raise ComparisonMismatch()
            if unit.missing:
                unit.counts["potentially_missing"] = unit.missing
            unit.pass_name, unit.key, unit.row_id = "targets", "", 0
    elif unit.pass_name == "targets":
        rows = db.execute(text(TARGETS), params).mappings().all()
        for row in rows:
            if row["matched_asset_id"] == unit.previous_target:
                raise ComparisonMismatch()
            unit.previous_target = unit.target = row["matched_asset_id"]
            unit.row_id = row["id"]
        if not rows:
            unit.pass_name, unit.done = "complete", True
    else:
        raise ComparisonMismatch()
    unit.sequence += 1
    save(db, state, "completion", unit)
    return unit


def summarize(store: "StagingStore") -> Summary:
    # Every bounded summary unit reacquires live authority; no aggregate can certify incomplete classification.
    while True:
        with measured("summary"), store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            unit = summary_step(db, state, store.settings.comparison_batch_size)
            from app.source_systems.progress import record_activity

            record_activity(
                run,
                "reading",
                f"Comparison summary: {unit.pass_name}; {unit.sequence} committed units; {unit.observations} observation versions checked.",
                force=unit.done,
            )
        if unit.done:
            return unit
