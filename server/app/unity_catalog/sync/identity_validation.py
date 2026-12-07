"""Recoverable global assertion streams over one immutable Unity enumeration epoch."""

from hashlib import sha256
from time import monotonic, perf_counter
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorDiscoveryError
from app.core.database.errors import sqlstate
from app.source_systems.progress import record_activity
from app.source_systems.telemetry import coordination_metric, phase
from app.unity_catalog.sync.staging_model import (
    StagedConflict,
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedObservation,
)

if TYPE_CHECKING:
    from app.unity_catalog.sync.staging_store import StagingStore

VERSION = 1
ROWS = 1000
Pass = Literal["identity", "locator", "collisions", "complete"]


class ValidationIncomplete(ConnectorDiscoveryError):
    # Unknown or contradictory evidence fails closed instead of certifying a partial identity barrier.
    user_message = "Unity selected-scope identity validation is incomplete"


class Assertion(BaseModel):
    # Provider tokens and locators retain exact string equality; digests only order candidate groups.
    id: int
    source_id: int
    key: str
    provider_identity: str | None
    locator: str

    def identity(self) -> str:
        # Match normalization's fallback when the provider has no canonical token.
        return self.provider_identity or self.locator


class Group(BaseModel):
    # A constant-size representative survives groups spanning pages, catalogs and worker attempts.
    key: str
    exact: str
    identity: str
    locator: str
    count: int = 1


class Checkpoint(BaseModel):
    # This is an algorithm-versioned receipt cursor, never a catalogue completeness flag by itself.
    version: int = VERSION
    input_id: str
    input_hash: str
    epoch: int
    watermark: int
    expected_rows: int | None = None
    pass_name: Pass = "identity"
    cursor_key: str = ""
    cursor_id: int = 0
    group: Group | None = None
    identity_rows: int = 0
    locator_rows: int = 0
    units: int = 0
    conflicts: int = 0
    retries: int = 0
    batch_rows: int = Field(default=ROWS, ge=1, le=ROWS)
    complete: bool = False


class Collision(BaseModel):
    # Rare digest collisions use bounded exact comparisons, not a hash-equality decision.
    version: int = VERSION
    input_id: str
    pass_name: Literal["identity", "locator"]
    key: str
    target_cursor: int = 0
    probe_cursor: int = 0
    target: Assertion | None = None


def _digest(value: object) -> str:
    # Reuse the discovery contract, including JSON string encoding, rather than another identity scheme.
    from app.unity_catalog.sync.staging_store import digest

    return digest(value)


def _assertion_digest(value: str) -> str:
    # Exact strings are always rechecked; the digest determines only stream membership.
    return _digest(value)


def _receipt_key(v: Checkpoint) -> str:
    # A lost acknowledgement resolves from this exact input/version/sequence on the next attempt.
    return _digest([v.input_id, VERSION, v.units])


def _save(db: Session, state: StagedDiscovery, v: Checkpoint) -> None:
    # Effects, immutable unit evidence and cursor advancement belong to the caller's single fenced transaction.
    value = v.model_dump(mode="json")
    db.add(
        StagedFinalizationReceipt(
            run_id=state.run_id,
            epoch=state.epoch,
            stage="identity_validation",
            key=_receipt_key(v),
            done=True,
            payload={
                "input_id": v.input_id,
                "version": VERSION,
                "sequence": v.units,
                "pass": v.pass_name,
                "checkpoint_digest": _digest(value),
            },
        )
    )
    state.validation = value


def freeze(db: Session, state: StagedDiscovery) -> None:
    # Lock the parent before selecting a watermark; database input guards serialize any in-flight staging writer.
    db.execute(
        select(StagedDiscovery.run_id)
        .where(StagedDiscovery.run_id == state.run_id)
        .with_for_update()
    )
    if state.validation:
        _load(db, state)
        return
    if state.phase != "discovery":
        raise ValidationIncomplete()
    watermark = (
        db.scalar(
            select(func.max(StagedObservation.id)).where(
                StagedObservation.run_id == state.run_id,
                StagedObservation.epoch == state.epoch,
            )
        )
        or 0
    )
    expected = (
        state.dispatch.get("observation_versions")
        if state.dispatch.get("enabled")
        else None
    )
    if expected is not None and not isinstance(expected, int):
        raise ValidationIncomplete()
    token = _digest(
        [
            VERSION,
            state.run_id,
            state.epoch,
            state.input_hash,
            watermark,
            state.pages,
            expected,
        ]
    )
    v = Checkpoint(
        input_id=token,
        input_hash=state.input_hash,
        epoch=state.epoch,
        watermark=watermark,
        expected_rows=expected,
    )
    state.phase = "validation"
    _save(db, state, v)


def _load(db: Session, state: StagedDiscovery) -> Checkpoint:
    # Receipts from another input, epoch, algorithm or manually altered checkpoint cannot authorize replay.
    v = Checkpoint.model_validate(state.validation)
    if (
        v.version != VERSION
        or v.epoch != state.epoch
        or v.input_hash != state.input_hash
    ):
        raise ValidationIncomplete()
    receipt = db.scalar(
        select(StagedFinalizationReceipt).where(
            StagedFinalizationReceipt.run_id == state.run_id,
            StagedFinalizationReceipt.epoch == state.epoch,
            StagedFinalizationReceipt.stage == "identity_validation",
            StagedFinalizationReceipt.key == _receipt_key(v),
        )
    )
    if receipt is None or receipt.payload.get("checkpoint_digest") != _digest(
        v.model_dump(mode="json")
    ):
        raise ValidationIncomplete()
    return v


def _rows(
    db: Session,
    state: StagedDiscovery,
    v: Checkpoint,
    pass_name: str,
    *,
    key: str | None = None,
    cursor: int = 0,
    limit: int | None = None,
) -> list[Assertion]:
    # Index order uses complete digest groups plus physical IDs; neither pages nor catalogs partition authority.
    column = "identity_key" if pass_name == "identity" else "locator_key"
    predicate = (
        f'o.{column}=:group_key COLLATE "C" AND o.id>:after'
        if key is not None
        else f'(o.{column},o.id)>(:cursor_key COLLATE "C",:cursor_id)'
    )
    query = text(f"""SELECT o.id,o.source_id,o.{column} AS key,o.provider_identity,o.locator
      FROM source_staged_observation o
      WHERE o.run_id::bigint=:run AND o.epoch=:epoch AND o.id<=:watermark AND {predicate}
      ORDER BY o.{column},o.id LIMIT :limit""")
    result = (
        db.execute(
            query,
            {
                "run": state.run_id,
                "epoch": v.epoch,
                "watermark": v.watermark,
                "group_key": key,
                "after": cursor,
                "cursor_key": v.cursor_key,
                "cursor_id": v.cursor_id,
                "limit": limit or v.batch_rows,
            },
        )
        .mappings()
        .all()
    )
    rows = [Assertion.model_validate(row) for row in result]
    for row in rows:
        exact = row.identity() if pass_name == "identity" else row.locator
        if (
            row.source_id != state.source_id
            or _assertion_digest(exact) != row.key
            or len(row.locator) > 700
            or (row.provider_identity is not None and len(row.provider_identity) > 255)
        ):
            raise ValidationIncomplete()
    return rows


def _insert(
    db: Session, state: StagedDiscovery, conflicts: set[tuple[str, str]]
) -> tuple[int, int]:
    # Existing conflict uniqueness makes duplicate witnesses and receipt-based recovery idempotent.
    if not conflicts:
        return 0, 0
    values = [
        {
            "run_id": state.run_id,
            "epoch": state.epoch,
            "reason": reason,
            "locator": locator,
            "key": sha256((reason + "\0" + locator).encode()).hexdigest(),
        }
        for reason, locator in sorted(conflicts)
    ]
    inserted = db.scalars(
        insert(StagedConflict)
        .values(values)
        .on_conflict_do_nothing(constraint="uq_staged_conflict_key")
        .returning(StagedConflict.locator)
    ).all()
    return len(inserted), sum(
        len(name.encode()) + 512 for name in inserted if name is not None
    )


def _queue_collision(
    db: Session, state: StagedDiscovery, v: Checkpoint, row: Assertion
) -> None:
    # Exact-key collisions are rare but remain explicitly recoverable; their work cannot be silently skipped.
    assert v.pass_name == "identity" or v.pass_name == "locator"
    c = Collision(input_id=v.input_id, pass_name=v.pass_name, key=row.key)
    db.execute(
        insert(StagedFinalizationReceipt)
        .values(
            run_id=state.run_id,
            epoch=state.epoch,
            stage="identity_collision",
            key=_digest([v.input_id, VERSION, v.pass_name, row.key]),
            done=False,
            payload=c.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(constraint="uq_staged_finalization_receipt")
    )


def _collision_step(
    db: Session, state: StagedDiscovery, v: Checkpoint
) -> set[tuple[str, str]]:
    # Pair candidates are keyset-bounded even for adversarial collisions; normal hot keys never need this fallback.
    receipt = db.scalar(
        select(StagedFinalizationReceipt)
        .where(
            StagedFinalizationReceipt.run_id == state.run_id,
            StagedFinalizationReceipt.epoch == state.epoch,
            StagedFinalizationReceipt.stage == "identity_collision",
            StagedFinalizationReceipt.done.is_(False),
        )
        .order_by(StagedFinalizationReceipt.id)
        .limit(1)
    )
    if receipt is None:
        if v.identity_rows != v.locator_rows or (
            v.expected_rows is not None and v.identity_rows != v.expected_rows
        ):
            raise ValidationIncomplete()
        v.pass_name, v.complete, state.phase = "complete", True, "accepted"
        return set()
    c = Collision.model_validate(receipt.payload)
    if c.version != VERSION or c.input_id != v.input_id:
        raise ValidationIncomplete()
    if c.target is None:
        found = _rows(
            db, state, v, c.pass_name, key=c.key, cursor=c.target_cursor, limit=1
        )
        if not found:
            receipt.done = True
            return set()
        c.target = found[0]
    rows = _rows(db, state, v, c.pass_name, key=c.key, cursor=c.probe_cursor)
    target = c.target
    bad = any(
        (row.identity() == target.identity() and row.id != target.id)
        if c.pass_name == "identity"
        else (row.locator == target.locator and row.identity() != target.identity())
        for row in rows
    )
    conflicts = (
        {
            (
                "identity_content" if c.pass_name == "identity" else "locator_identity",
                target.locator,
            )
        }
        if bad
        else set()
    )
    if bad or len(rows) < v.batch_rows:
        c.target_cursor, c.probe_cursor, c.target = target.id, 0, None
    else:
        c.probe_cursor = rows[-1].id
    receipt.payload = c.model_dump(mode="json")
    return conflicts


def step(db: Session, state: StagedDiscovery) -> tuple[Checkpoint, int]:
    # One work unit has a bounded compact row set; its caller reserves conflict bytes and commits the receipt atomically.
    v = _load(db, state)
    if v.complete:
        if state.phase not in {"accepted", "application", "finished"}:
            raise ValidationIncomplete()
        return v, 0
    if state.phase != "validation":
        raise ValidationIncomplete()
    conflicts: set[tuple[str, str]] = set()
    if v.pass_name == "collisions":
        conflicts = _collision_step(db, state, v)
    else:
        rows = _rows(db, state, v, v.pass_name)
        for row in rows:
            exact = row.identity() if v.pass_name == "identity" else row.locator
            if v.group is None or v.group.key != row.key:
                v.group = Group(
                    key=row.key,
                    exact=exact,
                    identity=row.identity(),
                    locator=row.locator,
                )
            elif exact != v.group.exact:
                _queue_collision(db, state, v, row)
            elif v.pass_name == "identity":
                # Two stored versions of the same exact identity are contradictory; identical claims already share one row.
                conflicts.update(
                    {
                        ("identity_content", v.group.locator),
                        ("identity_content", row.locator),
                    }
                )
                v.group.count = 2
            elif row.identity() != v.group.identity:
                conflicts.add(("locator_identity", row.locator))
            v.cursor_key, v.cursor_id = row.key, row.id
        if v.pass_name == "identity":
            v.identity_rows += len(rows)
        else:
            v.locator_rows += len(rows)
        if not rows:
            v.pass_name = "locator" if v.pass_name == "identity" else "collisions"
            v.cursor_key, v.cursor_id, v.group = "", 0, None
    count, size = _insert(db, state, conflicts)
    v.conflicts += count
    v.units += 1
    _save(db, state, v)
    return v, size


def validate(store: "StagingStore") -> None:
    # The coordinator yields existing queue capacity between short validation quanta instead of waiting on workers.
    started = monotonic()
    for _ in range(8):
        began = perf_counter()
        try:
            with phase("identity_validation"), store.transaction() as (db, run):
                state = db.get_one(StagedDiscovery, run.id)
                if not state.validation:
                    # Already accepted pre-rollout generations keep their original proven barrier.
                    if state.phase in {"accepted", "application", "finished"}:
                        return
                    raise ValidationIncomplete()
                v, size = step(db, state)
                if size:
                    store._reserve(db, state, size, 0, pages=0)
                coordination_metric("validation_units")
                coordination_metric("validation_complete", int(v.complete))
                record_activity(
                    run,
                    "reading",
                    f"Identity validation v{VERSION}: input {v.input_id[:12]}, pass {v.pass_name}, units {v.units}, identity rows {v.identity_rows}, locator rows {v.locator_rows}, conflict evidence {v.conflicts}, retries {v.retries}; {'complete' if v.complete else 'pending'}. ",
                    force=v.complete,
                )
            coordination_metric("validation_unit_seconds", perf_counter() - began)
            if v.complete:
                return
        except DBAPIError as error:
            if sqlstate(error) != "57014":
                raise
            with store.transaction() as (db, run):
                state = db.get_one(StagedDiscovery, run.id)
                v = _load(db, state)
                if v.batch_rows == 1:
                    raise ValidationIncomplete() from error
                v.batch_rows = max(1, v.batch_rows // 2)
                v.retries += 1
                v.units += 1
                _save(db, state, v)
                coordination_metric("validation_retries")
        if monotonic() - started >= 2:
            break
    from app.unity_catalog.sync.concurrency import park

    park(store)
