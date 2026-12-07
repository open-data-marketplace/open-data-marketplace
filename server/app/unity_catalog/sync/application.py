"""Apply accepted Unity claims with bounded, locked domain context and one durable receipt."""

from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import case, inspect, or_, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, attributes

from app.assets.model import Asset
from app.assets.source_batch import MAX_KEYS, MAX_ROWS, SourceBatch
from app.connectors.errors import ConnectorIdentityError, ConnectorTypeEvolutionError
from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.core.database.errors import sqlstate
from app.core.database.timestamps import preserve_updated_at
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_schemas import Decision
from app.source_systems.telemetry import coordination_metric, phase
from app.unity_catalog.connector.fingerprints import VERSION
from app.unity_catalog.sync.comparison import ComparisonMismatch, _projection
from app.unity_catalog.sync.comparison_queries import MATCH
from app.unity_catalog.sync.staging_model import StagedChange, StagedDiscovery

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext

# Reuse the exact phase 2B identity semantics, restricted to this application receipt's observations.
APPLICATION_MATCH = (
    MATCH.replace("o.id>:cursor", "o.id=ANY(:observations)")
    .replace(
        "p.matched_asset_id parent_asset_id",
        "coalesce(p.applied_asset_id,p.matched_asset_id) parent_asset_id",
    )
    .replace(
        "pa.id=p.matched_asset_id",
        "pa.id=coalesce(p.applied_asset_id,p.matched_asset_id)",
    )
)


def payload_bytes(batch: DiscoveryBatch) -> int:
    # Count the complete normalized transaction input, including derived containment, without logging its content.
    return len(batch.model_dump_json(exclude_unset=True).encode("utf-8"))


def replay_payload_bytes(assets: list[DiscoveredAsset]) -> int:
    # Replay adds empty evidence/warnings fields even to metadata batches; budget the exact final envelope.
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector

    return payload_bytes(
        UnityCatalogMetadataConnector._batch(assets).model_copy(
            update={"enumerations": (), "warnings": (), "is_complete": False}
        )
    )


def _same_version(value: object, timestamp: datetime) -> bool:
    # Absent or malformed legacy evidence cannot certify the current target, even if its content hash matches.
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value) == timestamp
    except ValueError:
        return False


def enabled(db: Session, context: "RunContext") -> bool:
    # Existing accepted runs retain their original application contract across rollout changes.
    return (
        context.discovery_mode == "staged"
        and db.get_one(StagedDiscovery, context.run_id).comparison.get(
            "application_mode", "legacy"
        )
        == "bulk"
    )


def current(db: Session) -> "UnityApplication | None":
    # Only trusted staged application transactions can defer domain-service flushes.
    value = db.info.get("unity_application")
    return value if isinstance(value, UnityApplication) else None


def refresh_initial_inventory_statistics(db: Session, assets_created: int) -> None:
    # First imports can outgrow an empty inventory before automatic maintenance updates its lookup estimates.
    if assets_created < 1000:
        return
    with phase("application_statistics"):
        estimated = db.scalar(
            text("SELECT reltuples FROM pg_class WHERE oid='asset'::regclass")
        )
        if estimated is not None and float(estimated) >= 1000:
            coordination_metric("application_statistics_reused")
            return
        try:
            # Refresh only identity lookup columns; retained metadata documents need no sampling for this repair.
            # A savepoint keeps optional maintenance timeouts from aborting the fenced Asset application.
            with db.begin_nested():
                db.execute(
                    text("""ANALYZE asset
                    (id,source_system_id,external_id,external_qualified_name,asset_type_id,origin,status)""")
                )
            coordination_metric("application_statistics_refreshed")
        except DBAPIError as error:
            if sqlstate(error) not in {"57014", "55P03"}:
                raise
            # Ordinary identity checks still run when maintenance cannot acquire its bounded database resources.
            coordination_metric("application_statistics_deferred")


class UnityApplication:
    def __init__(self, db: Session, context: "RunContext", batch: DiscoveryBatch):
        # Target locks precede revalidation; immutable staged predictions never authorize writes by themselves.
        from app.source_systems.model import SourceSystem, SourceSystemSyncRun

        refresh_initial_inventory_statistics(
            db, db.get_one(SourceSystemSyncRun, context.run_id).assets_created
        )

        self.context = context
        self.defer_column_writes = (context.performance_settings or {}).get(
            "defer_column_writes"
        ) is True
        # Keep the source strongly referenced before receipt adjustments; SQLAlchemy's identity map is otherwise weak.
        self.source = db.get_one(SourceSystem, context.source_id)
        # Published Mapping policies are immutable. Retain the current transaction's row so Asset flush hooks
        # do not reload it after every weak identity-map reference disappears; commit fences still recheck authority.
        self.scan_policy = (
            db.get(ScanPolicy, self.source.active_scan_policy_id)
            if self.source.active_scan_policy_id is not None
            else None
        )
        self.seen: set[int] = set()
        self.evaluated: set[int] = set()
        self.pending: list[Callable[[], None]] = []
        self.pending_inventory: list[Callable[[], None]] = []
        records: dict[str, StagedChange] = db.info["unity_comparison_batch"]
        self.records = records
        if len(batch.assets) != len(records):
            raise ComparisonMismatch()
        # Lock current targets before choosing the metadata shortcut; classification alone never authorizes reuse.
        targets = (
            db.execute(
                select(Asset.__table__)
                .where(
                    Asset.id.in_(
                        [
                            r.matched_asset_id
                            for r in records.values()
                            if r.matched_asset_id is not None
                        ]
                    ),
                    Asset.source_system_id == context.source_id,
                )
                .order_by(Asset.id)
                .with_for_update()
            )
            .mappings()
            .all()
        )
        claims = {r.matched_asset_id: r for r in records.values()}
        self.snapshots: dict[int, Asset] = {}
        for target in targets:
            record = claims[target["id"]]
            if (
                record.category == "unchanged"
                and record.fingerprint_version == VERSION
                and record.source_fingerprint is not None
                and record.facts.get("prior_fingerprint_version") == VERSION
                and target["external_id"] == record.resolved_identity
                and record.application_before is not None
                and record.application_before == record.application_after
                and record.facts.get("fingerprint_initialized") is False
                and record.facts.get("attributes_changed") is False
                and _same_version(
                    record.target_state.get("updated_at"), target["updated_at"]
                )
                and "attribute_versions" in record.target_state
                and target["status"] != "missing"
                and target["first_discovered_at"] is not None
                and target["assignment_resolved_at"] is not None
            ):
                # These are read-only endpoint projections, never attached or merged into the write session.
                self.snapshots[target["id"]] = Asset(**dict(target))
        self.batch = SourceBatch(
            db,
            context.source_id,
            batch,
            snapshots=self.snapshots,
            matched_ids={
                r.matched_asset_id
                for r in records.values()
                if r.matched_asset_id is not None
            },
        )
        db.info["source_import_batch"] = self.batch
        self.matches: dict[str, tuple[Asset | None, str]] = {}
        self.assets = self.batch.by_id
        for identifier in list(self.snapshots):
            record = claims[identifier]
            versions = [
                [value.id, value.updated_at.isoformat(timespec="microseconds")]
                for value in sorted(
                    self.batch.values[identifier], key=lambda value: value.id
                )
            ]
            if versions != record.target_state["attribute_versions"]:
                # Child edits can leave the parent version unchanged; retain domain handling when that proof is stale.
                self.materialize(db, identifier)
        state = db.get_one(StagedDiscovery, context.run_id)
        db.info["asset_history_provenance"] = {
            **db.info.get("asset_history_provenance", {}),
            "epoch": state.epoch,
        }
        rows = (
            db.execute(
                text(APPLICATION_MATCH),
                {
                    "run": context.run_id,
                    "epoch": state.epoch,
                    "source": context.source_id,
                    "observations": [r.observation_id for r in records.values()],
                    "limit": max(1, len(records)),
                    "kinds": sorted({i.asset_type_code for i in batch.assets}),
                },
            )
            .mappings()
            .all()
            if records
            else []
        )
        if len(rows) != len(records):
            raise ComparisonMismatch()
        items = {item.external_qualified_name: item for item in batch.assets}
        for row in rows:
            record = records[row["locator"]]
            item = items[row["locator"]]
            if record.reason == "policy_excluded":
                # Excluded observations retain inventory evidence but never exercise adoption or Asset mutation authority.
                continue
            if row["problem"]:
                raise ConnectorIdentityError()
            if record.reason == "unsupported_type_evolution":
                raise ConnectorTypeEvolutionError()
            if record.reason == "application_boundary":
                from app.external_applications.scan_service import ScanAuthorizationLost

                raise ScanAuthorizationLost()
            if (
                record.matched_asset_id != row["matched_id"]
                or record.resolved_identity != row["resolved_token"]
            ):
                # Identity/adoption changes require a fresh accepted calculation, never a locator-based fallback.
                raise ComparisonMismatch()
            target = self.assets.get(row["matched_id"])
            if row["matched_id"] is not None and target is None:
                raise ComparisonMismatch()
            self.matches[row["locator"]] = target, row["resolved_token"]
            # Steward changes are merged from current locked rows rather than rejected or overwritten using stale projections.
            root, _ = context.policy.identity(item)
            before, after = _projection(
                item,
                row["target"] or {},
                row["resolved_token"],
                root,
                row["parent_kind"] if item.asset_type_code == "column" else None,
            )
            attribute_changed = self._attributes_changed(item, target)
            moved = target is not None and (
                target.name != item.name
                or target.external_qualified_name != item.external_qualified_name
            )
            if (
                target is not None
                and target.id in self.snapshots
                and (before != after or attribute_changed or moved)
            ):
                # Definition/ownership changes observed under current locks also veto the provisional metadata shortcut.
                target = self.materialize(db, target.id)
                self.matches[row["locator"]] = target, row["resolved_token"]
            record.application_before, record.application_after = (
                before if target else None,
                after,
            )
            record.facts = {
                **record.facts,
                "application_revalidated": True,
                "application_changed": bool(
                    target and (before != after or attribute_changed or moved)
                ),
                "application_target_updated_at": target.updated_at.isoformat()
                if target
                else None,
            }
        # Inventory resolution includes current matched identities, old locators and every pinned namespace ancestor.
        from app.source_systems.sync_service import _chain

        source = self.source
        names = set(self.batch.locators)
        names.update(
            r.resolved_identity for r in records.values() if r.resolved_identity
        )
        for item in batch.assets:
            names.update(
                c.canonical_identity
                for c in _chain(
                    context, source, item.external_qualified_name, item.asset_type_code
                )
            )
        if len(names) > MAX_KEYS:
            raise ComparisonMismatch()
        inventory = list(
            db.scalars(
                select(DiscoveredContainer)
                .where(
                    DiscoveredContainer.source_system_id == context.source_id,
                    or_(
                        DiscoveredContainer.canonical_identity.in_(names),
                        DiscoveredContainer.imported_asset_id.in_(self.assets),
                    ),
                )
                .order_by(DiscoveredContainer.id)
                .with_for_update()
                .limit(MAX_ROWS + 1)
                # Provisional receipt adjustments must flush once with their final applied outcome, not during preload.
                .execution_options(autoflush=False)
            )
        )
        if len(inventory) > MAX_ROWS:
            raise ComparisonMismatch()
        self.inventory = {r.canonical_identity: r for r in inventory}
        self.imported = {
            r.imported_asset_id: r for r in inventory if r.imported_asset_id is not None
        }
        # Only admitted new leaf matches need IDs; excluded observations retain inventory evidence without application matches.
        self._column_creation_count = sum(
            item.asset_type_code == "column"
            and item.external_qualified_name in self.matches
            and self.matches[item.external_qualified_name][0] is None
            for item in batch.assets
        )
        self._column_ids: deque[int] | None = None
        db.info["unity_application"] = self

    def column_identifier(self, db: Session) -> int:
        # Sequence reservations are unique across writers and may leave harmless gaps after rollback.
        # Assigning these opaque IDs early lets leaf rows share ordinary ORM validation and the atomic receipt commit.
        if self._column_ids is None:
            self._column_ids = deque(
                db.scalars(
                    text(
                        "SELECT nextval(pg_get_serial_sequence('asset','id')) FROM generate_series(1,:count)"
                    ),
                    {"count": self._column_creation_count},
                )
            )
        if not self._column_ids:
            raise ComparisonMismatch()
        return self._column_ids.popleft()

    def flush_column_creations(self, db: Session) -> None:
        # Insert reserved leaf Assets before their inventory/typed rows; database ownership guards require real parents.
        if self.pending_inventory:
            db.flush()
            for action in self.pending_inventory:
                action()
            self.pending_inventory.clear()

    def materialize(self, db: Session, identifier: int) -> Asset:
        # A changed or uncertain target returns to the same locked domain path as all other semantic writes.
        self.snapshots.pop(identifier, None)
        asset = db.scalars(
            select(Asset)
            .where(Asset.id == identifier)
            .with_for_update(of=Asset)
            .execution_options(include_excluded_assets=True)
        ).one()
        # Replace read-only references too, so later parent/relationship checks see this transaction's observation.
        name = self.batch.previous_names.get(identifier)
        if name in self.batch.locators:
            self.batch.locators[name] = [
                asset if row.id == identifier else row
                for row in self.batch.locators[name]
            ]
        self.batch.remember(asset)
        return asset

    def prepare_mapping(
        self, db: Session, asset: Asset, decision: Decision, container_id: int | None
    ) -> Asset:
        # No cross-run mapping cache exists: every accepted object is evaluated with the pinned policy and current overrides.
        if asset.id not in self.snapshots:
            return asset
        from app.source_systems.scan_service import resolve_asset

        # Detached snapshots can be evaluated directly; only real ownership changes need a writable Asset and history.
        previous = self.assignment(asset)
        previous_time = asset.assignment_resolved_at
        resolve_asset(asset, decision, self.context.scan_policy_id, container_id)
        if self.assignment(asset) != previous:
            from app.assets.history_service import stage_existing

            current = self.materialize(db, asset.id)
            stage_existing(db, current, change_source="scan")
            return current
        # The observation phase records evaluation time without a semantic change or another Asset allocation.
        attributes.set_committed_value(asset, "assignment_resolved_at", previous_time)
        return asset

    @staticmethod
    def assignment(asset: Asset) -> tuple:
        # Timestamp-free equality covers every persisted mapping decision, including provenance and eligibility.
        return tuple(
            getattr(asset, field)
            for field in (
                "assignment_mode",
                "effective_data_domain_id",
                "resolved_domain_kind",
                "assignment_origin",
                "filter_group_id",
                "filter_group_policy_id",
                "filter_group_rule_index",
                "assignment_policy_id",
                "assignment_rule_id",
                "scan_eligible",
                "discovery_container_id",
            )
        )

    def resolve_mapping(
        self, asset: Asset, decision: Decision, container_id: int | None
    ) -> bool:
        # Preserve the latest-evaluation timestamp contract through one bounded write, while real decisions retain ORM hooks.
        from app.source_systems.scan_service import resolve_asset
        from app.source_systems.telemetry import current_scan

        created = inspect(asset).pending
        before = self.assignment(asset)
        previous_time = asset.assignment_resolved_at
        changed = resolve_asset(
            asset, decision, self.context.scan_policy_id, container_id
        )
        measurement = current_scan.get()
        if measurement is not None:
            key = (
                "metadata_snapshots"
                if asset.id in self.snapshots
                else "metadata_domain_path"
            )
            measurement.assets[key] = measurement.assets.get(key, 0) + 1
            measurement.assets["mapping_evaluated"] = (
                measurement.assets.get("mapping_evaluated", 0) + 1
            )
            measurement.assets.setdefault("mapping_reused", 0)
        if previous_time is not None and self.assignment(asset) == before:
            self.evaluated.add(asset.id)
            attributes.set_committed_value(
                asset, "assignment_resolved_at", previous_time
            )
        # Initial ownership belongs to creation, matching the immediate-insert path; only existing Assets count as reassigned.
        return changed and not created

    def _attributes_changed(self, item: DiscoveredAsset, target: Asset | None) -> bool:
        # Apply the same typed-value equality as the domain service, including meaningful multivalue order.
        from app.assets.attribute_values import (
            normalize_value,
            read_value,
            serialize_value,
        )

        if target is None:
            return False
        definitions = self.batch.definitions[self.batch.types[item.asset_type_code].id]
        stored = self.batch.values[target.id]
        for definition in definitions:
            if definition.code not in item.attributes:
                continue
            proposed = normalize_value(
                definition.data_type,
                definition.is_multi_value,
                item.attributes[definition.code],
            )
            previous = sorted(
                (v for v in stored if v.attribute_type_id == definition.id),
                key=lambda v: v.position,
            )
            if read_value(
                definition.data_type, definition.is_multi_value, previous
            ) != serialize_value(definition.is_multi_value, proposed):
                return True
        return False

    def observe(self, asset: Asset) -> None:
        # Only observation timestamps bypass ORM events; lifecycle restoration remains ordinary domain logic.
        if asset.first_discovered_at is None or asset.status == "missing":
            from app.assets.source_sync_service import mark_asset_seen

            mark_asset_seen(self.session, asset, self.context.started_at)
            return
        if asset.last_seen_at is None or asset.last_seen_at < self.context.started_at:
            self.seen.add(asset.id)
            attributes.set_committed_value(
                asset, "last_seen_at", self.context.started_at
            )

    @property
    def session(self) -> Session:
        # The bounded context is owned by exactly one application transaction.
        from sqlalchemy.orm import object_session

        session = object_session(next(iter(self.records.values())))
        assert session is not None
        return session

    def flush_observations(self, db: Session) -> None:
        # Semantic writes retain ORM hooks; one bounded UPDATE records observations without semantic audit events.
        with phase("application_observations"):
            db.flush()
            # The existing narrow exemption covers the database trigger as well as ORM onupdate expressions.
            with preserve_updated_at(db):
                # Coalesce presence and successful mapping evaluation without triggering semantic timestamps or audit listeners.
                if self.evaluated:
                    from app.assets.service import _utcnow

                    db.execute(
                        update(Asset)
                        .where(
                            Asset.id.in_(sorted(self.evaluated)),
                            Asset.source_system_id == self.context.source_id,
                        )
                        .values(
                            last_seen_at=case(
                                (
                                    or_(
                                        Asset.last_seen_at.is_(None),
                                        Asset.last_seen_at < self.context.started_at,
                                    ),
                                    self.context.started_at,
                                ),
                                else_=Asset.last_seen_at,
                            ),
                            assignment_resolved_at=_utcnow(),
                            updated_at=Asset.updated_at,
                        )
                        .execution_options(synchronize_session=False)
                    )
                remaining = self.seen - self.evaluated
                if remaining:
                    db.execute(
                        update(Asset)
                        .where(
                            Asset.id.in_(sorted(remaining)),
                            Asset.source_system_id == self.context.source_id,
                        )
                        .values(
                            last_seen_at=self.context.started_at,
                            updated_at=Asset.updated_at,
                        )
                        .execution_options(synchronize_session=False)
                    )
