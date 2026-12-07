"""Receipt-backed verification of one immutable Unity comparison, in bounded source-fenced units."""

from typing import TYPE_CHECKING, Literal

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import record_activity
from app.source_systems.telemetry import phase
from app.unity_catalog.sync.comparison import ComparisonMismatch
from app.unity_catalog.sync.comparison_units import (
    OBSERVATIONS,
    Summary,
    Unit,
    input_id,
    load,
    measured,
    save,
)
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)
from app.unity_catalog.sync.staging_store import digest

if TYPE_CHECKING:
    from app.unity_catalog.sync.staging_store import StagingStore

READY_OBSERVATIONS = OBSERVATIONS.replace(
    "matched_asset_id\n  FROM",
    "matched_asset_id,applied_asset_id,verified,resolved_identity\n  FROM",
)

VERSION = 1
Kind = Literal["applied", "missing"]


class Verification(Unit):
    # Receipts retain the exact input prefix and owner; a new attempt rechecks targets instead of trusting an inactive interval.
    algorithm: int = VERSION
    owner: str
    revision: int
    summary_sequence: int
    pass_name: str = "observations"
    key: str = ""
    row_id: int = 0
    observations: int = 0
    changes: int = 0
    positives: int = 0
    withheld: int = 0
    missing: int = 0
    restarts: int = 0
    evidence: str = ""
    pending: int = 0
    blocked_reason: str | None = None
    blocked_claim_id: int | None = None


CHANGES = """
WITH chosen AS MATERIALIZED (
 SELECT key,id,observation_id,category,matched_asset_id,applied_asset_id,verified,resolved_identity,locator
 FROM source_staged_change WHERE run_id=:run AND epoch=:epoch AND key>:key COLLATE "C"
 ORDER BY key LIMIT :limit
)
SELECT c.*,o.run_id observation_run,o.epoch observation_epoch FROM chosen c
LEFT JOIN source_staged_observation o ON o.id=c.observation_id ORDER BY c.key
"""
MISSING = """
WITH chosen AS MATERIALIZED (
 SELECT key,id,observation_id,category,matched_asset_id FROM source_staged_change
 WHERE run_id+0=:run AND epoch=:epoch AND category='potentially_missing' AND observation_id IS NULL AND key>='a:' COLLATE "C" AND key<'b' COLLATE "C" AND key>:key COLLATE "C"
 ORDER BY key LIMIT :limit
)
SELECT c.*,a.id target_id,a.status target_status,a.scan_eligible,a.source_system_id FROM chosen c
LEFT JOIN asset a ON a.id=c.matched_asset_id ORDER BY c.key
"""


def _owner(run: SourceSystemSyncRun) -> str:
    # A digest binds evidence to an attempt without putting the lease credential into progress, logs or receipts.
    return digest([run.lease_token])


def guard(
    db: Session, state: StagedDiscovery, kind: Kind, *, create: bool
) -> StagedFinalizationReceipt:
    # Only verification/terminal units lock this small guard; Asset writers never wait on a stage row while holding Assets.
    key = f"{kind}-v{VERSION}"
    if create:
        db.execute(
            insert(StagedFinalizationReceipt)
            .values(
                run_id=state.run_id,
                epoch=state.epoch,
                stage="readiness_guard",
                key=key,
                done=True,
                payload={
                    "input_id": input_id(state),
                    "algorithm": VERSION,
                    "revision": 0,
                    "active": True,
                },
            )
            .on_conflict_do_nothing()
        )
    result = db.scalar(
        select(StagedFinalizationReceipt)
        .where(
            StagedFinalizationReceipt.run_id == state.run_id,
            StagedFinalizationReceipt.epoch == state.epoch,
            StagedFinalizationReceipt.stage == "readiness_guard",
            StagedFinalizationReceipt.key == key,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        result is None
        or result.payload.get("input_id") != input_id(state)
        or result.payload.get("algorithm") != VERSION
    ):
        raise ComparisonMismatch()
    return result


def _summary(db: Session, state: StagedDiscovery) -> Summary:
    # Comparison's exact observation membership and extra-key checks are still required, not inferred from Asset totals.
    result = load(db, state, "completion", Summary)
    if (
        result is None
        or not result.done
        or state.comparison.get("status") not in {"calculated", "verified"}
    ):
        raise ComparisonMismatch()
    return result


def blocked(
    db: Session,
    state: StagedDiscovery,
    run: SourceSystemSyncRun,
    kind: Kind,
    before: Verification,
    claim: int,
    reason: str,
) -> Verification:
    # Persist a finding at the unchanged prefix; a failed range never advances the correctness cursor.
    before.pending = 1
    before.blocked_reason = reason
    before.blocked_claim_id = claim
    before.sequence += 1
    save(db, state, kind + "_verification", before)
    record_activity(
        run,
        "reconciling",
        f"Readiness {kind} blocked: {reason}; checked prefix retained.",
        level="error",
        force=True,
    )
    return before


def step(
    db: Session,
    state: StagedDiscovery,
    run: SourceSystemSyncRun,
    kind: Kind,
    limit: int,
) -> Verification:
    # The caller holds the source/run fence and stage row before this guard; target reads take no Asset locks.
    summary = _summary(db, state)
    locked = guard(db, state, kind, create=True)
    revision = locked.payload.get("revision")
    if type(revision) is not int:
        raise ComparisonMismatch()
    name = kind + "_verification"
    unit = load(db, state, name, Verification)
    if unit is None or unit.owner != _owner(run):
        # Takeover/authorized resume rechecks all mutable facts; sequence advancement keeps old receipts immutable.
        unit = Verification(
            input_id=input_id(state),
            epoch=state.epoch,
            owner=_owner(run),
            revision=revision,
            summary_sequence=summary.sequence,
            sequence=unit.sequence if unit else 0,
            restarts=unit.restarts + 1 if unit else 0,
            pass_name="observations" if kind == "applied" else "missing",
        )
        locked.payload = {**locked.payload, "active": True}
    if (
        unit.algorithm != VERSION
        or unit.revision != revision
        or unit.summary_sequence != summary.sequence
    ):
        raise ComparisonMismatch()
    if unit.done:
        return unit
    before = unit.model_copy(deep=True)
    params = {
        "run": state.run_id,
        "epoch": state.epoch,
        "key": unit.key,
        "cursor": unit.row_id,
        "limit": limit,
    }
    if unit.pass_name == "observations" and kind == "applied":
        # The immutable observations choose each range before status filtering, so an empty pending set cannot scan a run.
        rows = db.execute(text(READY_OBSERVATIONS), params).mappings().all()
        links = rows
        linked = {row["observation_id"]: row for row in rows}
        if len(linked) != len(rows):
            raise ComparisonMismatch()
        ids = [
            row["applied_asset_id"]
            for row in links
            if row["applied_asset_id"] is not None
        ]
        targets = (
            {
                row.id: row
                for row in db.execute(
                    select(Asset.id, Asset.source_system_id, Asset.external_id)
                    .where(Asset.id.in_(ids))
                    .execution_options(include_excluded_assets=True)
                )
            }
            if ids
            else {}
        )
        for row in rows:
            link = linked[row["observation_id"]]
            if (
                row["change_id"] is None
                or row["linked_observation"] != row["observation_id"]
                or row["key"] != "o:" + str(row["observation_id"])
            ):
                raise ComparisonMismatch()
            if row["category"] == "withheld":
                if link["applied_asset_id"] is not None:
                    raise ComparisonMismatch()
                unit.withheld += 1
            else:
                target = targets.get(link["applied_asset_id"])
                if (
                    row["category"] == "potentially_missing"
                    or target is None
                    or target.source_system_id != state.source_id
                    or target.external_id != link["resolved_identity"]
                    or state.comparison.get("mode") == "verify"
                    and link["verified"] is not True
                ):
                    return blocked(
                        db,
                        state,
                        run,
                        kind,
                        before,
                        row["change_id"],
                        "unapplied_unverified_or_target_changed",
                    )
                unit.positives += 1
            unit.key, unit.row_id = row["identity_key"], row["observation_id"]
            unit.observations += 1
        if not rows:
            if unit.observations != summary.observations:
                raise ComparisonMismatch()
            unit.pass_name, unit.key, unit.row_id = "changes", "", 0
    elif unit.pass_name == "changes" and kind == "applied":
        rows = db.execute(text(CHANGES), params).mappings().all()
        for row in rows:
            if row["observation_id"] is None:
                if row["category"] != "potentially_missing" or row["key"] != "a:" + str(
                    row["matched_asset_id"]
                ):
                    raise ComparisonMismatch()
                unit.missing += 1
            elif (
                row["key"] != "o:" + str(row["observation_id"])
                or row["observation_run"] != state.run_id
                or row["observation_epoch"] != state.epoch
            ):
                raise ComparisonMismatch()
            unit.key = row["key"]
            unit.changes += 1
        if not rows:
            if (
                unit.changes != summary.changes
                or unit.missing != summary.missing
                or unit.changes != unit.observations + unit.missing
            ):
                raise ComparisonMismatch()
            unit.done = True
    elif unit.pass_name == "missing" and kind == "missing":
        # Missing keys form an immutable contiguous namespace; target predicates are evaluated only after this bounded selection.
        rows = db.execute(text(MISSING), params).mappings().all()
        for row in rows:
            if (
                row["category"] != "potentially_missing"
                or row["observation_id"] is not None
                or row["key"] != "a:" + str(row["matched_asset_id"])
                or row["target_id"] is None
                or row["source_system_id"] != state.source_id
                or row["target_status"] != "missing"
                or row["scan_eligible"] is not True
            ):
                raise ComparisonMismatch()
            unit.key = row["key"]
            unit.missing += 1
        if not rows:
            if (
                unit.missing != summary.missing
                or unit.missing != run.assets_marked_missing
            ):
                raise ComparisonMismatch()
            unit.done = True
    else:
        raise ComparisonMismatch()
    unit.evidence = digest(
        [
            unit.evidence,
            unit.key,
            unit.row_id,
            unit.observations,
            unit.changes,
            unit.missing,
        ]
    )
    unit.sequence += 1
    save(db, state, name, unit)
    record_activity(
        run,
        "reconciling",
        f"Readiness {kind}: {unit.sequence} units; {unit.observations} observation claims; {unit.missing} missing claims verified.",
        force=unit.done,
    )
    return unit


def ensure(store: "StagingStore", kind: Kind) -> None:
    # Every unit is independently durable and reacquires execution authority; no worker waits or remote I/O occurs here.
    if store.context.discovery_mode != "staged":
        return

    def operation() -> Verification | None:
        # Stage-before-guard lock ordering matches claim writers; Asset invalidators lock only the guard.
        with (
            phase("readiness_verification"),
            measured("readiness_" + kind),
            store.transaction() as (db, run),
        ):
            state = db.get_one(StagedDiscovery, run.id, with_for_update=True)
            if not state.comparison or state.comparison.get("mode") == "off":
                return None
            return step(db, state, run, kind, store.settings.comparison_batch_size)

    while True:
        unit = store.unit(operation)
        if unit is None:
            return
        if unit.pending:
            raise ComparisonMismatch()
        if unit.done:
            return


def require(
    db: Session, state: StagedDiscovery, run: SourceSystemSyncRun, kind: Kind
) -> Verification:
    # Terminal success uses one locked revision and qualified receipt, never another whole-input absence query.
    summary = _summary(db, state)
    locked = guard(db, state, kind, create=False)
    unit = load(db, state, kind + "_verification", Verification)
    if (
        unit is None
        or not unit.done
        or unit.pending
        or unit.algorithm != VERSION
        or unit.owner != _owner(run)
        or unit.revision != locked.payload.get("revision")
        or unit.summary_sequence != summary.sequence
    ):
        raise ComparisonMismatch()
    if kind == "missing" and unit.missing != run.assets_marked_missing:
        raise ComparisonMismatch()
    return unit
