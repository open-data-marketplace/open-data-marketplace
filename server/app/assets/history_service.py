"""Explicit, transaction-local coordination of previous semantic Asset state."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import Update, event, inspect, select, text
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction, object_session

from app.assets.attribute_values import read_value
from app.assets.history_model import AssetHistory
from app.assets.history_policy import (
    ASSET_FIELDS,
    CONTEXT_FIELDS,
    SCHEMA_VERSION,
    Snapshot,
    attribute_included,
    build_snapshot,
    change_category,
    differences,
)
from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue
from app.audit.context import (
    AuditContext,
    MissingAuditContextError,
    current_audit_context,
)
from app.source_systems.model import SourceSystem

WINDOW_SIZE = 500
# Version 1 snapshots keep their historical keys so a rename never invents an Asset transition.
_HISTORY_ATTRIBUTE_NAMES = {
    "mapping_group_id": "filter_group_id",
    "mapping_group_policy_id": "filter_group_policy_id",
    "mapping_group_rule_index": "filter_group_rule_index",
}
_KEY = "asset_history_coordinator"
_LATEST = text("""
SELECT wanted.asset_id, COALESCE(last.revision_number, 0) + 1 AS revision_number
FROM unnest(CAST(:asset_ids AS integer[])) AS wanted(asset_id)
LEFT JOIN LATERAL (
    SELECT revision_number FROM asset_history
    WHERE asset_id = wanted.asset_id
    ORDER BY revision_number DESC LIMIT 1
) AS last ON true
""")


class HistoryCaptureError(RuntimeError):
    """A writer cannot safely commit complete previous-state evidence."""


@dataclass(frozen=True)
class Entry:
    asset_id: int
    before: Snapshot
    actor: AuditContext
    change_source: str
    scan_run_id: int | None
    provenance_json: str


@dataclass
class Frame:
    entries: dict[int, Entry] = field(default_factory=dict)
    created: set[int] = field(default_factory=set)
    released: bool = False


@dataclass
class Coordinator:
    root: SessionTransaction
    frames: dict[SessionTransaction, Frame] = field(default_factory=dict)
    sealed: set[int] = field(default_factory=set)
    frontiers: dict[int, int] = field(default_factory=dict)
    enabled: bool = False


def _coordinator(db: Session) -> Coordinator:
    # State belongs to the actual database transaction, never to a reused Session.
    root = db.get_transaction()
    if root is None:
        db.begin()
        root = db.get_transaction()
    assert root is not None
    current = db.info.get(_KEY)
    if not isinstance(current, Coordinator) or current.root is not root:
        current = Coordinator(root)
        db.info[_KEY] = current
    return current


def _frame(db: Session, coordinator: Coordinator) -> Frame:
    transaction = db.get_nested_transaction() or coordinator.root
    return coordinator.frames.setdefault(transaction, Frame())


def _created(coordinator: Coordinator, asset_id: int) -> bool:
    return any(asset_id in frame.created for frame in coordinator.frames.values())


def _staged(coordinator: Coordinator, asset_id: int) -> bool:
    return any(asset_id in frame.entries for frame in coordinator.frames.values())


def _sealed(coordinator: Coordinator, asset: Asset) -> bool:
    frontier = coordinator.frontiers.get(asset.source_system_id or 0, 0)
    return asset.id in coordinator.sealed or asset.id <= frontier


def mark_created(db: Session, asset: Asset) -> None:
    # Insert bookkeeping is not history capture; later initialization stays creation-excluded.
    if asset.id is not None:
        coordinator = _coordinator(db)
        _frame(db, coordinator).created.add(asset.id)


@event.listens_for(Asset, "after_insert")
def _inserted(_mapper: object, _connection: object, asset: Asset) -> None:
    db = object_session(asset)
    if db is not None:
        mark_created(db, asset)


def _values(
    db: Session, assets: Sequence[Asset] | Sequence[int], *, cached: bool
) -> tuple[dict[int, dict[str, JsonValue]], dict[int, dict[str, JsonValue]]]:
    # Definitions are deliberately not active-filtered: retained inactive values remain evidence.
    from app.assets.source_batch import current_batch

    identifiers = [item if isinstance(item, int) else item.id for item in assets]
    grouped: dict[tuple[int, int], list[AssetAttributeValue]] = defaultdict(list)
    definitions: dict[int, AssetAttributeType] = {}
    batch = current_batch(db) if cached else None
    if batch is not None and all(
        identifier in batch.values for identifier in identifiers
    ):
        definitions = {
            definition.id: definition
            for items in batch.definitions.values()
            for definition in items
        }
        for identifier in identifiers:
            for value in batch.values[identifier]:
                grouped[identifier, value.attribute_type_id].append(value)
        missing = {key[1] for key in grouped} - definitions.keys()
        if missing:
            definitions.update(
                (definition.id, definition)
                for definition in db.scalars(
                    select(AssetAttributeType)
                    .where(AssetAttributeType.id.in_(missing))
                    .with_for_update(read=True)
                )
            )
    else:
        for definition, value in db.execute(
            select(AssetAttributeType, AssetAttributeValue)
            .join(
                AssetAttributeValue,
                AssetAttributeValue.attribute_type_id == AssetAttributeType.id,
            )
            .where(AssetAttributeValue.asset_id.in_(identifiers))
            .order_by(AssetAttributeValue.position)
            .execution_options(autoflush=False)
        ):
            definitions[definition.id] = definition
            grouped[value.asset_id, definition.id].append(value)
    values: dict[int, dict[str, JsonValue]] = defaultdict(dict)
    descriptors: dict[int, dict[str, JsonValue]] = defaultdict(dict)
    for (identifier, definition_id), rows in grouped.items():
        definition = definitions[definition_id]
        if attribute_included(definition.code):
            values[identifier][definition.code] = read_value(
                definition.data_type,
                definition.is_multi_value,
                sorted(rows, key=lambda row: row.position),
            )
            descriptors[identifier][definition.code] = {
                "data_type": definition.data_type,
                "is_multi_value": definition.is_multi_value,
            }
    return values, descriptors


def stage_existing(
    db: Session, asset: Asset, *, change_source: str | None = None
) -> None:
    stage_existing_many(db, [asset], change_source=change_source)


def stage_existing_many(
    db: Session, assets: Sequence[Asset], *, change_source: str | None = None
) -> None:
    """Freeze locked preimages before any participating scalar or EAV mutation."""
    import json

    if not assets:
        return
    coordinator = _coordinator(db)
    coordinator.enabled = True
    candidates = []
    for asset in assets:
        if inspect(asset).pending:
            continue
        if _sealed(coordinator, asset):
            raise HistoryCaptureError("Asset history unit was already finalized")
        if _created(coordinator, asset.id) or _staged(coordinator, asset.id):
            continue
        if not inspect(asset).persistent:
            raise HistoryCaptureError(
                "Historical pre-state requires a locked persistent Asset"
            )
        candidates.append(asset)
    if not candidates:
        return
    actor = current_audit_context(db)
    if actor is None or actor.actor_kind == "anonymous":
        raise MissingAuditContextError("Asset history requires a trusted actor")
    lease = db.info.get("scan_lease")
    run_id = getattr(lease, "run_id", None)
    source = change_source or (
        "scan"
        if run_id is not None
        else "system"
        if actor.actor_kind == "system"
        else "api"
        if actor.actor_kind in ("agent", "application")
        else "user"
    )
    provenance = TypeAdapter(dict[str, JsonValue]).validate_python(
        db.info.get("asset_history_provenance", {})
    )
    if run_id is not None:
        provenance.setdefault(
            "stage", str(db.info.get("scan_commit_purpose", "application"))
        )
        provenance["execution_generation"] = getattr(lease, "generation", None)
    frame = _frame(db, coordinator)
    for offset in range(0, len(candidates), WINDOW_SIZE):
        window = candidates[offset : offset + WINDOW_SIZE]
        with db.no_autoflush:
            values, definitions = _values(db, window, cached=True)
            for asset in window:
                scalar = {
                    name: getattr(asset, _HISTORY_ATTRIBUTE_NAMES.get(name, name))
                    for name in (*ASSET_FIELDS, *CONTEXT_FIELDS, "metadata_json")
                }
                frame.entries[asset.id] = Entry(
                    asset.id,
                    build_snapshot(scalar, values[asset.id], definitions[asset.id]),
                    actor,
                    source,
                    run_id,
                    json.dumps(provenance, sort_keys=True),
                )


def finalize_history_unit(
    db: Session,
    *,
    asset_ids: Sequence[int] | None = None,
    seal_source_id: int | None = None,
) -> None:
    """Settle accepted state and append net evidence without committing the owner's unit."""
    import json

    coordinator = db.info.get(_KEY)
    if not isinstance(coordinator, Coordinator):
        return
    if db.in_nested_transaction():
        raise HistoryCaptureError(
            "History must be finalized by the root transaction owner"
        )
    frame = coordinator.frames.get(coordinator.root)
    wanted = set(asset_ids) if asset_ids is not None else None
    entries = [
        entry
        for entry in (frame.entries.values() if frame is not None else ())
        if wanted is None or entry.asset_id in wanted
    ]
    if not entries:
        return
    db.flush()
    assert frame is not None
    for offset in range(0, len(entries), WINDOW_SIZE):
        window = entries[offset : offset + WINDOW_SIZE]
        ids = sorted(entry.asset_id for entry in window)
        rows: dict[int, Mapping[str, object]] = {
            int(row["id"]): {str(key): value for key, value in row.items()}
            for row in db.execute(
                select(Asset.__table__)
                .where(Asset.id.in_(ids))
                .execution_options(include_excluded_assets=True)
            ).mappings()
        }
        values, definitions = _values(db, ids, cached=False)
        changed: list[tuple[Entry, dict[str, JsonValue]]] = []
        for entry in window:
            if entry.asset_id not in rows:
                raise HistoryCaptureError(
                    "Asset disappeared before history finalization"
                )
            accepted = rows[entry.asset_id]
            after = build_snapshot(
                {
                    **accepted,
                    **{
                        historical: accepted[current]
                        for historical, current in _HISTORY_ATTRIBUTE_NAMES.items()
                    },
                },
                values[entry.asset_id],
                definitions[entry.asset_id],
            )
            delta = differences(entry.before, after)
            if delta:
                changed.append((entry, delta))
        if changed:
            revisions = {
                int(row.asset_id): int(row.revision_number)
                for row in db.execute(
                    _LATEST, {"asset_ids": [entry.asset_id for entry, _ in changed]}
                )
            }
            db.add_all(
                AssetHistory(
                    asset_id=entry.asset_id,
                    revision_number=revisions[entry.asset_id],
                    schema_version=SCHEMA_VERSION,
                    previous_state_json=entry.before.document(),
                    changed_fields_json=delta,
                    change_source=entry.change_source,
                    change_category=change_category(delta),
                    actor_kind=entry.actor.actor_kind,
                    actor_id=entry.actor.actor_id,
                    user_id=entry.actor.user_id,
                    agent_id=entry.actor.agent_id,
                    application_id=entry.actor.application_id,
                    on_behalf_of_user_id=entry.actor.on_behalf_of_user_id,
                    operation_id=entry.actor.operation_id,
                    request_id=entry.actor.request_id,
                    correlation_id=entry.actor.correlation_id,
                    scan_run_id=entry.scan_run_id,
                    provenance_json=json.loads(entry.provenance_json),
                )
                for entry, delta in changed
            )
        db.flush()
        for identifier in ids:
            frame.entries.pop(identifier)
        if seal_source_id is not None:
            coordinator.frontiers[seal_source_id] = max(
                coordinator.frontiers.get(seal_source_id, 0), max(ids)
            )
        else:
            coordinator.sealed.update(ids)


def lock_asset(
    db: Session, asset_id: int, *, destination_source_id: int | None = None
) -> Asset:
    # Source-first locking matches scanner/deletion fencing; refresh and revalidate the pre-read.
    previous_source = db.scalar(
        select(Asset.source_system_id).where(Asset.id == asset_id)
    )
    sources = sorted(
        {
            value
            for value in (previous_source, destination_source_id)
            if value is not None
        }
    )
    if sources:
        list(
            db.scalars(
                select(SourceSystem)
                .where(SourceSystem.id.in_(sources))
                .order_by(SourceSystem.id)
                .with_for_update(of=SourceSystem)
                .execution_options(populate_existing=True)
            )
        )
    asset = db.get(
        Asset,
        asset_id,
        with_for_update={"of": Asset},
        populate_existing=True,
    )
    if asset is None:
        raise HTTPException(404, "Asset not found")
    if asset.source_system_id != previous_source:
        raise HTTPException(409, "Asset Source changed concurrently; retry")
    return asset


@event.listens_for(Session, "before_flush")
def _validate_writes(db: Session, _context: object, _instances: object) -> None:
    # This guard detects missing/late orchestration; it never reconstructs or captures history.
    coordinator = db.info.get(_KEY)
    strict = db.info.get("asset_history_required", False)
    if not strict and not (
        isinstance(coordinator, Coordinator) and coordinator.enabled
    ):
        return
    for record in list(db.dirty) + list(db.deleted) + list(db.new):
        if isinstance(record, Asset):
            if record in db.deleted:
                if db.info.get("asset_history_source_purge"):
                    continue
                raise HistoryCaptureError(
                    "Physical Asset deletion requires owning Source deletion"
                )
            if inspect(record).pending:
                continue
            semantic = any(
                inspect(record)
                .attrs[_HISTORY_ATTRIBUTE_NAMES.get(name, name)]
                .history.has_changes()
                for name in (*ASSET_FIELDS, "metadata_json")
            )
            if not semantic:
                continue
            identifier = record.id
        elif isinstance(record, AssetAttributeValue):
            identifier = record.asset_id
            if identifier is None:
                continue
        else:
            continue
        if isinstance(coordinator, Coordinator) and _created(coordinator, identifier):
            continue
        if not isinstance(coordinator, Coordinator) or not _staged(
            coordinator, identifier
        ):
            raise HistoryCaptureError(
                "Semantic Asset write has no open history pre-state"
            )


@event.listens_for(Session, "before_commit")
def _validate_finalization(db: Session) -> None:
    # SAVEPOINT release is not a committed Asset transition.
    if db.in_nested_transaction():
        return
    coordinator = db.info.get(_KEY)
    if isinstance(coordinator, Coordinator) and any(
        frame.entries for frame in coordinator.frames.values()
    ):
        raise HistoryCaptureError(
            "Asset history was not finalized by its transaction owner"
        )


@event.listens_for(Session, "do_orm_execute")
def _validate_bulk_write(state: ORMExecuteState) -> None:
    # Bulk writers cannot bypass pre-state capture; only the narrow existing observation SQL is exempt.
    db = state.session
    coordinator = db.info.get(_KEY)
    if not db.info.get("asset_history_required") and not (
        isinstance(coordinator, Coordinator) and coordinator.enabled
    ):
        return
    if not (state.is_update or state.is_delete or state.is_insert):
        return
    table = getattr(state.statement, "table", None)
    name = getattr(table, "name", None)
    if name not in ("asset", "asset_attribute_value"):
        return
    if db.info.get("asset_history_source_purge"):
        return
    if name == "asset" and isinstance(state.statement, Update):
        columns = {
            key if isinstance(key, str) else key.key
            for key in (state.statement._values or {})
        }
        if columns and columns <= {
            "last_seen_at",
            "assignment_resolved_at",
            "updated_at",
        }:
            return
    identifier = state.execution_options.get("asset_history_values")
    if name == "asset_attribute_value" and type(identifier) is int:
        if isinstance(coordinator, Coordinator) and (
            _created(coordinator, identifier) or _staged(coordinator, identifier)
        ):
            return
    raise HistoryCaptureError(
        "Bulk Asset mutation requires an explicit history-aware writer"
    )


@event.listens_for(Session, "after_commit")
def _released(db: Session) -> None:
    coordinator = db.info.get(_KEY)
    nested = db.get_nested_transaction()
    if isinstance(coordinator, Coordinator) and nested is not None:
        coordinator.frames.setdefault(nested, Frame()).released = True


@event.listens_for(Session, "after_rollback")
def _rolled_back(db: Session) -> None:
    coordinator = db.info.get(_KEY)
    nested = db.get_nested_transaction()
    if isinstance(coordinator, Coordinator) and nested is not None:
        coordinator.frames.setdefault(nested, Frame()).released = False


@event.listens_for(Session, "after_transaction_end")
def _ended(db: Session, transaction: SessionTransaction) -> None:
    # Internal flush transactions are not savepoints and must not consume their parent's frame.
    if transaction.parent is None:
        db.info.pop("asset_history_source_purge", None)
        db.info.pop("asset_history_provenance", None)
    coordinator = db.info.get(_KEY)
    if not isinstance(coordinator, Coordinator):
        return
    if transaction is coordinator.root:
        db.info.pop(_KEY, None)
    elif transaction.nested:
        child = coordinator.frames.pop(transaction, None)
        if child is None or not child.released:
            return
        parent = transaction.parent
        while parent is not None and parent.parent is not None and not parent.nested:
            parent = parent.parent
        assert parent is not None
        frame = coordinator.frames.setdefault(parent, Frame())
        frame.created.update(child.created)
        for identifier, entry in child.entries.items():
            frame.entries.setdefault(identifier, entry)
