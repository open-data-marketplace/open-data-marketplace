"""Atomic, bounded discovery receipts with the existing source and authorization fence."""

import json
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter
from typing import TYPE_CHECKING

from pydantic import JsonValue, SecretStr, TypeAdapter
from sqlalchemy import Text, cast, delete, exists, func, or_, select, text, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset
from app.core.config import UnityStagingSettings
from app.core.credentials import decrypt_password, encrypt_password
from app.core.database.errors import sqlstate
from app.source_systems.connection_identity import configuration_key
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.progress import record_activity
from app.source_systems.telemetry import (
    ScanTelemetry,
    coordination_metric,
    current_scan,
    phase,
)
from app.unity_catalog.connector.fingerprints import VERSION
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedChange,
    StagedConflict,
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedObservation,
    StagedPage,
    StagedPopulation,
)

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext


# The matching expression index prevents an unseen run estimate from selecting a run-only backscan.
_PAGE_PARENT_LOOKUP = text("""SELECT observed.locator, observed.identity
                FROM unnest(CAST(:keys AS text[]), CAST(:names AS text[])) wanted(key, name)
                CROSS JOIN LATERAL (
                  SELECT o.locator, coalesce(o.provider_identity,o.locator) identity
                  FROM source_staged_observation o
                  WHERE o.run_id + 0=:run AND o.epoch=:epoch
                    AND o.locator_key=wanted.key COLLATE "C" AND o.locator=wanted.name COLLATE "C"
                  LIMIT :maximum
                ) observed LIMIT :maximum""")

# The matching expression index prevents an unseen run estimate from selecting a run-only backscan.
_PAGE_IDENTITY_COUNT = text("""SELECT count(*) FROM unnest(CAST(:identities AS text[])) wanted(key)
                    CROSS JOIN LATERAL (
                      SELECT 1 FROM source_staged_observation o
                      WHERE o.run_id + 0=:run AND o.epoch=:epoch AND o.identity_key=wanted.key COLLATE "C"
                      LIMIT 1
                    ) observed""")

# Resolve at most two links per selected observation before inspecting run ownership.
# Keeping run selectivity outside the point probe prevents a fresh run's estimate
# from choosing a run-wide scan; a second link is enough to reject ambiguity.
_REPLAY_CATEGORY_POINTS = text("""
SELECT wanted.identifier, p.*
FROM unnest(CAST(:identifiers AS bigint[])) WITH ORDINALITY wanted(identifier,position)
LEFT JOIN LATERAL (
 WITH point AS MATERIALIZED (
  SELECT id claim_id,observation_id,run_id,epoch,key,category,fingerprint_version
  FROM source_staged_change WHERE observation_id=wanted.identifier LIMIT 2
 ) SELECT * FROM point
) p ON true ORDER BY wanted.position,p.claim_id
""")


def _replay_categories(
    db: Session, state: StagedDiscovery, identifiers: list[int]
) -> dict[int, str]:
    # Detached budgeting uses only a completed, input/algorithm-qualified comparison;
    # these categories never replace live authority or application-time target checks.
    from app.unity_catalog.sync.comparison import CATEGORIES, ComparisonMismatch
    from app.unity_catalog.sync.comparison_units import Summary, load

    if not identifiers:
        return {}
    started = perf_counter()
    coordination_metric("replay_category_batches")
    try:
        summary = load(db, state, "completion", Summary)
        if (
            len(set(identifiers)) != len(identifiers)
            or state.comparison.get("mode") not in {"calculate", "verify"}
            or state.comparison.get("status") not in {"calculated", "verified"}
            or state.comparison.get("version") != VERSION
            or summary is None
            or not summary.done
        ):
            raise ComparisonMismatch()
        records = db.execute(
            _REPLAY_CATEGORY_POINTS, {"identifiers": identifiers}
        ).mappings()
        categories: dict[int, str] = {}
        for row in records:
            identifier, category = row["identifier"], row["category"]
            # Fail closed on absent, foreign, duplicate or malformed claims. Missing
            # candidates have a separate namespace and cannot budget observations.
            if (
                identifier in categories
                or row["claim_id"] is None
                or row["observation_id"] != identifier
                or row["run_id"] != state.run_id
                or row["epoch"] != state.epoch
                or row["key"] != "o:" + str(identifier)
                or row["fingerprint_version"] != VERSION
                or category not in CATEGORIES
                or category == "potentially_missing"
            ):
                raise ComparisonMismatch()
            categories[identifier] = category
        if len(categories) != len(identifiers):
            raise ComparisonMismatch()
        coordination_metric("replay_category_rows", len(categories))
        return categories
    except BaseException:
        coordination_metric("replay_category_failures")
        raise
    finally:
        # Fixed-size aggregate telemetry adds no receipt, commit or per-Asset event.
        elapsed = perf_counter() - started
        coordination_metric("replay_category_seconds", elapsed)
        measurement = current_scan.get()
        if measurement is not None:
            key = "max_replay_category_seconds"
            measurement.coordination[key] = max(measurement.coordination[key], elapsed)


def digest(value: object) -> str:
    # Stable digests identify receipts and normalized content; they never skip source discovery.
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class StagingLimit(ConnectorDiscoveryError):
    """Exceeding an evidence budget fails closed without certifying truncated inventory."""


@dataclass(frozen=True)
class Population:
    # Only detached scalar checkpoint values survive beyond the short repository transaction.
    id: int
    epoch: int
    operation: str
    catalog: str | None
    schema: str | None
    locator: str | None
    ordinal: int
    token: str | None


def population(
    operation: str,
    catalog: str | None,
    schema: str | None,
    locator: str | None,
    kinds: list[str],
    status: str = "pending",
) -> dict[str, object]:
    # Namespace work is deterministic and is created atomically with the page that discovered its parent.
    return dict(
        key=digest(
            [operation, catalog, schema, locator]
            if operation in {"directories", "columns"}
            else [operation, catalog, schema]
        ),
        operation=operation,
        catalog=catalog,
        schema_name=schema,
        locator=locator,
        kinds=kinds,
        status=status,
    )


class StagingStore:
    def __init__(
        self,
        context: "RunContext",
        factory: Callable[[], Session],
        settings: UnityStagingSettings,
    ):
        # Ownership and connection inputs remain local to this execution attempt, never cached as authorization.
        self.context, self.factory = context, factory
        # A resumed job retains its effective request budget across worker quanta.
        pinned = context.performance_settings or {}
        self.settings = settings.model_copy(
            update={
                # Historical runs retain independent schema reads; new runs pin their bounded optimization.
                "native_schema_batch_size": pinned.get("native_schema_batch_size", 0),
                # Old jobs without grouping evidence retain their original single-population replay.
                "application_creation_cost": pinned.get("application_creation_cost"),
                "compact_progress": pinned.get("compact_progress", False) is True,
                "enumeration_replay_count": pinned.get("enumeration_replay_count", 1),
                "enumeration_replay_excluded_catalogs": pinned.get(
                    "enumeration_replay_excluded_catalogs", False
                ),
                "enumeration_replay_bytes": pinned.get(
                    "enumeration_replay_bytes", 65536
                ),
                "enumeration_replay_seconds": pinned.get(
                    "enumeration_replay_seconds", 0.25
                ),
                "provider_requests_per_second": pinned.get(
                    "request_rate", settings.provider_requests_per_second
                ),
                "discovery_quantum_pages": pinned.get(
                    "quantum_pages", settings.discovery_quantum_pages
                ),
                "discovery_quantum_seconds": pinned.get(
                    "quantum_seconds", settings.discovery_quantum_seconds
                ),
                "discovery_quantum_bytes": pinned.get(
                    "quantum_bytes", settings.discovery_quantum_bytes
                ),
            }
        )

    def unit[Result](self, operation: Callable[[], Result]) -> Result:
        # Reuse the scanner's bounded retries only for transactions PostgreSQL explicitly aborted.
        from app.source_systems.execution_lease import retry_unit

        return retry_unit(self.context.lease, operation)

    @contextmanager
    def transaction(
        self, *, read_only: bool = False
    ) -> Iterator[tuple[Session, SourceSystemSyncRun]]:
        # Every stage commit repeats the same live authority and generation checks as Asset application.
        from app.source_systems.sync_service import _running

        with self.factory() as db, db.begin():
            db.info["scan_commit_purpose"] = "checkpoint"
            acquiring = perf_counter()
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            coordination_metric(
                "connection_acquire_seconds", perf_counter() - acquiring
            )
            coordination_metric("connection_acquires")
            run = _running(db, self.context.run_id, self.context.lease)
            source = db.get_one(SourceSystem, self.context.source_id)
            connection = db.scalar(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source.id
                )
            )
            if (
                connection is None
                or configuration_key(source, connection) != self.context.connection_key
            ):
                raise ConnectorDiscoveryError()
            yield db, run
            if read_only:
                # Read-only checkpoint selection cannot lose a receipt or hide an accidental mutation.
                if db.new or db.deleted or any(db.is_modified(row) for row in db.dirty):
                    raise RuntimeError("Read-only staging unit attempted a mutation")
                db.rollback()

    def initialize(self) -> None:
        # A resumed run must retain exactly the original scope, connection and immutable policy inputs.
        with self.transaction(read_only=self.context.lease.child_id is not None) as (
            db,
            run,
        ):
            key = self.context.staging_input_hash or digest(
                [
                    self.context.connection_key,
                    self.context.scope.model_dump(mode="json"),
                    run.scan_policy_id,
                    run.mapping_snapshot,
                    run.lineage_snapshot,
                ]
            )
            if run.scan_policy_id != self.context.scan_policy_id:
                raise ConnectorDiscoveryError()
            state = db.get(StagedDiscovery, run.id)
            if state is not None:
                if state.input_hash != key:
                    raise ConnectorDiscoveryError()
                # Rollout configuration changes cannot switch an accepted run's comparison contract during recovery.
                if state.comparison.get("application_mode", "legacy") not in {
                    "legacy",
                    "bulk",
                }:
                    raise ConnectorDiscoveryError()
                if (
                    state.comparison.get("application_mode") == "bulk"
                    and state.comparison.get("mode", "off") == "off"
                ):
                    raise ConnectorDiscoveryError()
                self.settings = self.settings.model_copy(
                    update={
                        "comparison_mode": state.comparison.get("mode", "off"),
                        "application_mode": state.comparison.get(
                            "application_mode", "legacy"
                        ),
                    }
                )
                return
            if (
                self.settings.application_mode == "bulk"
                and self.settings.comparison_mode == "off"
            ):
                raise ConnectorDiscoveryError()
            db.add(
                StagedDiscovery(
                    run_id=run.id,
                    source_id=run.source_system_id,
                    input_hash=key,
                    scope=self.context.scope.model_dump(mode="json"),
                    dispatch={
                        "enabled": self.settings.concurrent_catalogs,
                        "requests": 0,
                    },
                    comparison={
                        "mode": self.settings.comparison_mode,
                        "application_mode": self.settings.application_mode,
                        "version": VERSION,
                        "status": "pending",
                    },
                )
            )
            db.flush()
            self._reserve(db, db.get_one(StagedDiscovery, run.id), 4096, 0, pages=0)
            self._root(db, 1)
            record_activity(
                run, "reading", "Discovery: durable Unity staging initialized."
            )

    def _root(self, db: Session, epoch: int) -> None:
        # Restarted epochs never inherit abandoned child coverage or continuation tokens.
        db.add(
            StagedPopulation(
                run_id=self.context.run_id,
                epoch=epoch,
                **population("catalogs", None, None, None, ["catalog"]),
            )
        )

    def pending_table_schemas(self, checkpoint: Population, limit: int) -> list[str]:
        # Prefetch only already admitted pending siblings in the same fenced catalog and discovery epoch.
        with self.transaction(read_only=True) as (db, _):
            return [
                name
                for name in db.scalars(
                    select(StagedPopulation.schema_name)
                    .where(
                        StagedPopulation.run_id == self.context.run_id,
                        StagedPopulation.epoch == checkpoint.epoch,
                        func.md5(StagedPopulation.catalog)
                        == func.md5(checkpoint.catalog),
                        StagedPopulation.catalog == checkpoint.catalog,
                        StagedPopulation.operation == "tables",
                        StagedPopulation.status == "pending",
                        StagedPopulation.schema_name.is_not(None),
                    )
                    .order_by(StagedPopulation.id)
                    .limit(limit)
                )
                if name is not None
            ]

    def next_population(
        self, *, catalog: str | None = None, root_only: bool = False
    ) -> Population | None:
        # Close the repository transaction before returning a checkpoint for remote I/O.
        with self.transaction(read_only=catalog is not None or root_only) as (db, _):
            state = db.get_one(StagedDiscovery, self.context.run_id)
            if state.phase != "discovery":
                return None
            row = db.scalar(
                select(StagedPopulation)
                .where(
                    StagedPopulation.run_id == state.run_id,
                    StagedPopulation.epoch == state.epoch,
                    StagedPopulation.status == "pending",
                    *(
                        [
                            func.md5(StagedPopulation.catalog) == func.md5(catalog),
                            StagedPopulation.catalog == catalog,
                        ]
                        if catalog is not None
                        else []
                    ),
                    *([StagedPopulation.operation == "catalogs"] if root_only else []),
                )
                .order_by(StagedPopulation.id)
                .limit(1)
            )
            if row is None:
                if catalog is not None or root_only:
                    return None
                with phase("identity_validation"):
                    self._validate_keys(db, state)
                record_activity(
                    db.get_one(SourceSystemSyncRun, state.run_id),
                    "reading",
                    "Identity validation: enumeration input frozen; global validation is pending.",
                )
                return None
            return Population(
                row.id,
                row.epoch,
                row.operation,
                row.catalog,
                row.schema_name,
                row.locator,
                row.next_page,
                decrypt_password(row.token_ciphertext).get_secret_value()
                if row.token_ciphertext
                else None,
            )

    def restart_epoch(self) -> None:
        # Rejected/expired tokens abandon the whole selected-scope enumeration, never just its failure marker.
        with self.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            if state.phase != "discovery" or state.epoch >= self.settings.max_epochs:
                raise StagingLimit()
            from app.unity_catalog.sync.concurrency import revoke_children

            revoke_children(db, run.id)
            # The restarting child atomically abandons its own lease with every old-epoch sibling.
            if self.context.lease.child_id is not None:
                from app.source_systems.execution_lease import transfer_lease

                transfer_lease(db, self.context.lease, "epoch")
            state.dispatch = {
                **state.dispatch,
                "unique_observations": 0,
                "observation_versions": 0,
            }
            from app.source_systems.scope_history import abandon_discovery_history

            abandon_discovery_history(db, run.id, state.epoch)
            state.epoch += 1
            state.populations += 1
            if state.populations > self.settings.max_populations:
                raise StagingLimit()
            self._reserve(db, state, 4096, 0, pages=0)
            self._root(db, state.epoch)
            record_activity(
                run,
                "reading",
                "Discovery: continuation rejected; starting a new enumeration epoch. Earlier coverage is abandoned.",
                level="warning",
            )

    def _reserve(
        self,
        db: Session,
        state: StagedDiscovery,
        size: int,
        attempts: int,
        *,
        pages: int = 1,
    ) -> None:
        # A short database-wide staging lock serializes logical quotas, not provider discovery or Asset application.
        db.execute(text("SELECT pg_advisory_xact_lock(73492017)"))
        total = (
            db.scalar(
                select(func.coalesce(func.sum(StagedDiscovery.bytes_reserved), 0))
            )
            or 0
        )
        if (
            state.bytes_reserved + size > self.settings.max_run_bytes
            or total + size > self.settings.max_total_bytes
            or state.pages + pages > self.settings.max_pages
            or state.attempts + attempts > self.settings.max_observations
        ):
            raise StagingLimit()
        state.bytes_reserved += size
        state.attempts += attempts
        state.pages += pages

    def commit_page(
        self,
        checkpoint: Population,
        assets: list[DiscoveredAsset],
        children: list[dict[str, object]],
        next_token: str | None,
        *,
        status: str = "complete",
        diagnostic: str | None = None,
        lineage: dict[str, dict[str, JsonValue]] | None = None,
    ) -> int:
        # Normalization and bounded payload construction happen before taking any repository lock.
        records: list[dict[str, object]] = []
        for item in assets:
            payload = item.model_dump(mode="json", exclude_unset=True)
            records.append(
                dict(
                    identity_key=digest(
                        item.external_id or item.external_qualified_name
                    ),
                    provider_identity=item.external_id,
                    locator_key=digest(item.external_qualified_name),
                    locator=item.external_qualified_name,
                    parent_locator=item.external_qualified_name.rsplit("/", 1)[0]
                    if item.asset_type_code != "catalog"
                    else None,
                    parent_identity=(item.metadata_json or {}).get("parent_identity"),
                    object_type=item.asset_type_code,
                    payload_hash=digest(payload),
                    payload=payload,
                    availability=sorted(
                        {
                            *item.model_fields_set,
                            *("attributes." + key for key in item.attributes),
                            *(
                                "metadata_json." + key
                                for key in (item.metadata_json or {})
                            ),
                        }
                    ),
                    lineage=(lineage or {}).get(item.external_qualified_name, {}),
                )
            )
        encoded = json.dumps(
            [records, children, next_token, status, diagnostic], sort_keys=True
        )
        size = len(encoded.encode()) + 1024 + 512 * (len(records) + len(children))
        if (
            len(records) > self.settings.max_page_rows
            or size > self.settings.max_page_bytes
            or (next_token is not None and len(next_token.encode()) > 8192)
        ):
            raise StagingLimit()
        signature = digest([records, children, next_token, status, diagnostic])
        with phase("staging"), self.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            pop = db.get_one(StagedPopulation, checkpoint.id)
            if (
                state.epoch != checkpoint.epoch
                or pop.run_id != run.id
                or pop.epoch != state.epoch
                or state.phase != "discovery"
            ):
                raise ConnectorDiscoveryError()
            prior = db.scalar(
                select(StagedPage).where(
                    StagedPage.population_id == pop.id,
                    StagedPage.ordinal == checkpoint.ordinal,
                )
            )
            if prior is not None:
                if prior.content_hash != signature:
                    proof = TypeAdapter(dict[str, JsonValue]).validate_python(
                        {
                            "observations": [row["payload"] for row in records],
                            "content_hash": signature,
                            "request_hash": digest(checkpoint.token),
                            "next_token_hash": digest(next_token),
                        }
                    )
                    if self._conflict(db, state, "page_replay_changed", None, proof):
                        self._reserve(db, state, size, len(records), pages=0)
                    pop.status, pop.diagnostic = "failed", "ambiguous_identity"
                # Exact receipt replay does not advance counters, observations, or checkpoint a second time.
                return size
            if pop.next_page != checkpoint.ordinal or pop.status != "pending":
                raise ConnectorDiscoveryError()
            self._reserve(db, state, size, len(records))
            if next_token is not None and (
                next_token == checkpoint.token
                or db.scalar(
                    select(
                        exists().where(
                            StagedPage.population_id == pop.id,
                            StagedPage.request_hash == digest(next_token),
                        )
                    )
                )
            ):
                status, diagnostic, next_token = "failed", "enumeration_failed", None
            receipt = StagedPage(
                run_id=run.id,
                population_id=pop.id,
                epoch=state.epoch,
                ordinal=checkpoint.ordinal,
                request_hash=digest(checkpoint.token),
                content_hash=signature,
                observed=len(records),
                replayed=0,
                lineage=TypeAdapter(dict[str, JsonValue]).validate_python(
                    lineage or {}
                ),
            )
            db.add(receipt)
            db.flush()
            # Record physical parent identities even when relationship import is disabled.
            parents: dict[str, set[str]] = defaultdict(set)
            for row in records:
                parents[str(row["locator"])].add(
                    str(row["provider_identity"] or row["locator"])
                )
            # Many Columns share a Table; each exact parent name needs only one probe per page.
            parent_names = {
                str(row["parent_locator"])
                for row in records
                if row["parent_locator"] is not None
            }
            # Correlated point probes keep a new run's stale cardinality estimates from scanning its growing inventory.
            names = sorted(parent_names)
            parent_rows = db.execute(
                _PAGE_PARENT_LOOKUP,
                {
                    "keys": [digest(name) for name in names],
                    "names": names,
                    "run": run.id,
                    "epoch": state.epoch,
                    "maximum": self.settings.max_page_rows + 1,
                },
            ).all()
            if len(parent_rows) > self.settings.max_page_rows:
                raise StagingLimit()
            for name, identity in parent_rows:
                parents[name].add(identity)
            for row in records:
                if row["parent_identity"] is None:
                    candidates = parents.get(str(row["parent_locator"]), set())
                    row["parent_identity"] = (
                        next(iter(candidates)) if len(candidates) == 1 else None
                    )
            from app.external_applications.scan_service import (
                ScanAuthorizationLost,
                execution_receipt,
            )

            # Staging checks live application scope per page; existing per-Asset authorization probes remain unchanged.
            application = execution_receipt(db, run.id)
            if application is not None:
                for item in assets:
                    name = item.external_qualified_name
                    if not (
                        name == application.qualified_name
                        or name.startswith(application.qualified_name + "/")
                    ) or (
                        item.asset_type_code == "catalog"
                        and item.external_id != application.provider_identity
                    ):
                        raise ScanAuthorizationLost()
            # Progress counts are page-bounded and commit with receipts; API/SSE never recount the full inventory.
            new_identities = 0
            if state.dispatch.get("enabled"):
                identities = {str(row["identity_key"]) for row in records}
                # Each distinct page identity needs only existence, not all retained versions or a whole-run aggregate.
                existing = (
                    db.scalar(
                        _PAGE_IDENTITY_COUNT,
                        {
                            "identities": sorted(identities),
                            "run": run.id,
                            "epoch": state.epoch,
                        },
                    )
                    or 0
                )
                new_identities = len(identities) - existing
            new_count = 0
            for start in range(0, len(records), self.settings.insert_batch_size):
                # Insert-only canonical versions preserve conflicting payloads instead of overwriting them.
                rows = [
                    {
                        **row,
                        "run_id": run.id,
                        "source_id": self.context.source_id,
                        "epoch": state.epoch,
                        "page_id": receipt.id,
                    }
                    for row in records[start : start + self.settings.insert_batch_size]
                ]
                new_count += len(
                    db.scalars(
                        insert(StagedObservation.__table__)
                        .on_conflict_do_nothing(
                            constraint="uq_staged_observation_version"
                        )
                        .returning(StagedObservation.id),
                        rows,
                    ).all()
                )
            receipt.replayed = len(records) - new_count
            state.replays += receipt.replayed
            if state.dispatch.get("enabled"):
                unique = state.dispatch.get("unique_observations", 0)
                versions = state.dispatch.get("observation_versions", 0)
                assert isinstance(unique, int) and isinstance(versions, int)
                state.dispatch = {
                    **state.dispatch,
                    "unique_observations": unique + new_identities,
                    "observation_versions": versions + new_count,
                }
            for start in range(0, len(children), self.settings.insert_batch_size):
                rows = [
                    {**child, "run_id": run.id, "epoch": state.epoch}
                    for child in children[
                        start : start + self.settings.insert_batch_size
                    ]
                ]
                if rows:
                    added = len(
                        db.scalars(
                            insert(StagedPopulation.__table__)
                            .on_conflict_do_nothing(
                                constraint="uq_staged_population_key"
                            )
                            .returning(StagedPopulation.id),
                            rows,
                        ).all()
                    )
                    state.populations += added
                    if state.populations > self.settings.max_populations:
                        raise StagingLimit()
            pop.next_page += 1
            pop.token_ciphertext = (
                encrypt_password(SecretStr(next_token)) if next_token else None
            )
            pop.status = "pending" if next_token else status
            from app.source_systems.scan_diagnostics import VISIBILITY_LIMITS

            if diagnostic and diagnostic not in VISIBILITY_LIMITS:
                # Only accepted page receipts increment grouped diagnostics; exact replay returns above.
                from app.source_systems.scan_history import (
                    add_diagnostic,
                    ensure_scan_operation,
                )

                add_diagnostic(
                    db,
                    ensure_scan_operation(db, run),
                    "list_catalogs" if pop.operation == "catalogs" else "read_metadata",
                    "warning",
                    diagnostic,
                )
            # Later pages cannot certify a population that had selective or invalid evidence earlier.
            visibility_limits = VISIBILITY_LIMITS
            if (
                diagnostic == "browse_only_visibility"
                and pop.diagnostic == "visibility_unverified"
            ):
                pop.diagnostic = diagnostic
            elif (
                pop.diagnostic is None
                or diagnostic
                and diagnostic not in visibility_limits
            ):
                pop.diagnostic = diagnostic
            if pop.diagnostic and pop.status in {"complete", "limited"}:
                pop.status = (
                    "limited" if pop.diagnostic in visibility_limits else "incomplete"
                )
            from app.source_systems.model import SourceSystem
            from app.source_systems.scope_history import ScopeHistoryBatch

            ScopeHistoryBatch(
                db,
                run,
                db.get_one(SourceSystem, self.context.source_id),
                self.context.namespace_kinds,
            ).discovery_page(
                assets,
                locator=pop.locator,
                epoch=state.epoch,
                status=pop.status,
                diagnostic=diagnostic,
            )
            record_activity(
                run,
                "reading",
                f"Staging: committed page; {new_count} distinct observation versions, {receipt.replayed} exact replays.",
            )
        # Report the bounded normalized footprint only after the independent page transaction commits.
        return size

    def _conflict(
        self,
        db: Session,
        state: StagedDiscovery,
        reason: str,
        locator: str | None,
        payload: dict[str, JsonValue] | None = None,
    ) -> bool:
        # A durable conflict holds both the conflicting locator and its descendants out of accepted replay.
        return (
            db.scalar(
                insert(StagedConflict)
                .values(
                    run_id=state.run_id,
                    epoch=state.epoch,
                    reason=reason,
                    locator=locator,
                    key=digest([reason, locator, payload]),
                    payload=payload,
                )
                .on_conflict_do_nothing(constraint="uq_staged_conflict_key")
                .returning(StagedConflict.id)
            )
            is not None
        )

    def _refresh_identity_statistics(self, db: Session, state: StagedDiscovery) -> None:
        # Planner evidence helps bounded comparisons; it must never replace or prevent mandatory identity validation.
        if state.attempts < 1000:
            return
        with phase("staging_statistics"):
            estimated = db.scalar(
                text("""
                SELECT c.reltuples * coalesce(s.most_common_freqs[
                  array_position(s.most_common_vals::text::integer[], :run)], 0)
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                JOIN pg_stats s ON s.schemaname=n.nspname AND s.tablename=c.relname
                WHERE n.nspname=current_schema() AND c.relname='source_staged_observation'
                  AND s.attname='run_id'
            """),
                {"run": state.run_id},
            )
            if estimated is not None and float(estimated) >= state.attempts / 2:
                coordination_metric("staging_statistics_reused")
                return
            try:
                # Sampling only lookup columns avoids expensive provider payload/lineage statistics across retained runs.
                # The SAVEPOINT confines optional maintenance failure; ordinary fences still protect the outer unit.
                with db.begin_nested():
                    db.execute(
                        text("""ANALYZE source_staged_observation
                      (run_id,epoch,id,object_type,identity_key,locator_key,locator,
                       provider_identity,parent_identity,parent_locator,payload_hash)""")
                    )
                coordination_metric("staging_statistics_refreshed")
            except DBAPIError as error:
                if sqlstate(error) not in {"57014", "55P03"}:
                    raise
                # Statement/lock timeout is an optimization gap, not permission to skip the selected-scope barrier.
                coordination_metric("staging_statistics_deferred")

    def _validate_keys(self, db: Session, state: StagedDiscovery) -> None:
        # Freeze the selected epoch before bounded global key streams; no source-sized Python inventory is collected.
        self._refresh_identity_statistics(db, state)
        from app.unity_catalog.sync.identity_validation import freeze

        freeze(db, state)

    def held(self, locator):
        # Literal prefix comparison preserves exact case and treats percent/underscore as ordinary names.
        return exists(
            select(StagedConflict.id).where(
                StagedConflict.run_id == self.context.run_id,
                StagedConflict.epoch == StagedDiscovery.epoch,
                or_(
                    StagedConflict.locator.is_(None),
                    locator == StagedConflict.locator,
                    func.left(locator, func.length(StagedConflict.locator) + 1)
                    == StagedConflict.locator + "/",
                ),
            )
        )

    def _next_replay(
        self,
    ) -> tuple[
        list[DiscoveredAsset], dict[str, JsonValue] | None, tuple[str, int] | None, bool
    ]:
        # Materialize one detached replay chunk before retrying or applying any Asset writes.
        enumeration: dict[str, JsonValue] | None
        with self.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            if state.phase not in {"accepted", "application"}:
                raise ConnectorDiscoveryError()
            if state.phase == "accepted":
                record_activity(
                    run,
                    "reading",
                    "Replay: applying accepted durable observations through the existing Asset services.",
                )
            state.phase = "application"
            sizes = db.execute(
                select(
                    StagedObservation.id,
                    func.octet_length(cast(StagedObservation.payload, Text)),
                )
                .join(
                    StagedDiscovery,
                    StagedDiscovery.run_id == StagedObservation.run_id,
                )
                .where(
                    StagedObservation.run_id == run.id,
                    StagedObservation.epoch == state.epoch,
                    StagedObservation.id > state.observation_cursor,
                    ~self.held(StagedObservation.locator),
                )
                .order_by(StagedObservation.id)
                .limit(self.context.batch_size)
            ).all()
            # Inspect at most the row limit's scalar lengths before fetching JSON; large rows cannot defeat the input budget.
            identifiers, total = [], 0
            for identifier, size in sizes:
                if total + size > 2 * self.context.application_batch_bytes:
                    break
                identifiers.append(identifier)
                total += size
            if sizes and not identifiers:
                raise StagingLimit()
            rows = (
                db.execute(
                    select(StagedObservation.id, StagedObservation.payload)
                    .where(StagedObservation.id.in_(identifiers))
                    .order_by(StagedObservation.id)
                ).all()
                if identifiers
                else []
            )
            if rows:
                assets = [
                    DiscoveredAsset.model_validate(payload) for _, payload in rows
                ]
                from app.unity_catalog.sync.application import replay_payload_bytes

                # Derived containment also consumes payload bytes; trim a monotonic prefix before advancing its receipt.
                if replay_payload_bytes(assets) > self.context.application_batch_bytes:
                    low, high = 0, len(assets)
                    while low < high:
                        middle = (low + high + 1) // 2
                        if (
                            replay_payload_bytes(assets[:middle])
                            <= self.context.application_batch_bytes
                        ):
                            low = middle
                        else:
                            high = middle - 1
                    if low == 0:
                        raise StagingLimit()
                    assets = assets[:low]
                    rows = rows[:low]
                if self.settings.application_creation_cost is not None:
                    # New identities require domain validation, inventory, assignment and typed values; unchanged observations keep 500-row batches.
                    identifiers = [row[0] for row in rows]
                    categories = (
                        _replay_categories(db, state, identifiers)
                        if self.settings.comparison_mode != "off"
                        # The legacy comparison-off path has no classification;
                        # budget every observation conservatively as a creation.
                        else {identifier: "new" for identifier in identifiers}
                    )
                    cost, keep = 0, 0
                    for (identifier, _), asset in zip(rows, assets, strict=True):
                        added = (
                            8 + len(asset.attributes)
                            if categories[identifier] == "new"
                            else 0
                        )
                        if cost + added > self.settings.application_creation_cost:
                            break
                        cost += added
                        keep += 1
                    if not keep:
                        raise StagingLimit()
                    rows, assets = rows[:keep], assets[:keep]
                    coordination_metric("creation_replay_cost", cost)
                    coordination_metric("max_creation_replay_cost", cost)
                cursor = ("observation", rows[-1][0])
                enumeration = None
                complete = False
            else:
                populations = db.scalars(
                    select(StagedPopulation)
                    .where(
                        StagedPopulation.run_id == run.id,
                        StagedPopulation.epoch == state.epoch,
                        StagedPopulation.id > state.enumeration_cursor,
                    )
                    .order_by(StagedPopulation.id)
                    .limit(self.settings.enumeration_replay_count)
                ).all()
                if not populations:
                    bad = db.scalar(
                        select(
                            exists().where(
                                StagedPopulation.run_id == run.id,
                                StagedPopulation.epoch == state.epoch,
                                StagedPopulation.status.not_in(
                                    ["complete", "limited", "excluded", "not_requested"]
                                ),
                            )
                        )
                    )
                    conflicts = db.scalar(
                        select(
                            exists().where(
                                StagedConflict.run_id == run.id,
                                StagedConflict.epoch == state.epoch,
                            )
                        )
                    )
                    measurement = current_scan.get()
                    if measurement is not None:
                        measurement.assets.update(
                            staging_attempts=state.attempts,
                            staging_replays=state.replays,
                        )
                        record_replay_diagnostics(db, state, measurement)
                    assets, enumeration, cursor, complete = (
                        [],
                        None,
                        None,
                        not bad and not conflicts,
                    )
                else:
                    # One accepted parent/epoch owns the prefix; only explicit negative evidence may cross catalogs.
                    started, size = perf_counter(), 0
                    grouped: list[JsonValue] = []
                    first = populations[0]
                    from app.unity_catalog.sync.enumeration_replay import (
                        compatible,
                        withheld_populations,
                    )

                    withheld = withheld_populations(
                        db, run.id, state.epoch, populations
                    )
                    reason = (
                        "count"
                        if len(populations) == self.settings.enumeration_replay_count
                        else "input_end"
                    )
                    last = first.id
                    for pop in populations:
                        if not compatible(
                            first,
                            pop,
                            excluded_catalogs=self.settings.enumeration_replay_excluded_catalogs,
                            withheld=withheld,
                        ):
                            reason = "boundary"
                            break
                        from app.unity_catalog.sync.enumeration_replay import (
                            evidence as enumeration_evidence,
                        )

                        evidence = enumeration_evidence(pop, withheld)
                        cost = len(json.dumps(evidence).encode()) + 64
                        if size + cost > self.settings.enumeration_replay_bytes:
                            if not grouped:
                                raise StagingLimit()
                            reason = "bytes"
                            break
                        if (
                            grouped
                            and perf_counter() - started
                            >= self.settings.enumeration_replay_seconds
                        ):
                            reason = "time"
                            break
                        grouped.append(evidence)
                        size += cost
                        last = pop.id
                    # Offered groups are attempt telemetry; committed population counts live with application metrics.
                    coordination_metric(f"enumeration_replay_yield_{reason}")
                    enumeration = {"group": grouped}
                    # The starting cursor prevents an offered stale prefix from skipping or duplicating evidence.
                    assets, cursor, complete = (
                        [],
                        (f"enumeration:{state.epoch}:{state.enumeration_cursor}", last),
                        False,
                    )
        return assets, enumeration, cursor, complete

    def replay(
        self,
    ) -> Iterator[
        tuple[
            list[DiscoveredAsset],
            dict[str, JsonValue] | None,
            tuple[str, int] | None,
            bool,
        ]
    ]:
        # Checkpoint reads are retryable safe units; committed Asset cursors choose the next chunk.
        while True:
            with phase("replay"):
                chunk = self.unit(self._next_replay)
            yield chunk
            if chunk[2] is None:
                return


def record_replay_diagnostics(
    db: Session, state: StagedDiscovery, measurement: ScanTelemetry
) -> None:
    # Totals are optional display evidence; contradictory receipts remain required integrity failures.
    from sqlalchemy.exc import DBAPIError

    from app.unity_catalog.sync.comparison_units import Summary, load

    # Flush required caller work before the optional SAVEPOINT; business write errors must propagate.
    db.flush()
    try:
        # A database timeout rolls back only this read, leaving required finalization and fencing usable.
        with db.begin_nested():
            summary = load(db, state, "completion", Summary)
        if summary is not None and summary.done:
            measurement.assets["staging_unique_observed_identities"] = (
                summary.identities
            )
            # Historical name: physical non-held versions, including structural/non-imported observations.
            measurement.assets["unique_assets_observed"] = summary.replay_observations
            state.comparison = {
                **state.comparison,
                "replay_diagnostics": "available_qualified_summary",
            }
            return
        diagnostic = "unavailable_no_qualified_summary"
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) not in {"57014", "55P03"}:
            raise
        diagnostic = "unavailable_database_budget"
    measurement.assets.pop("staging_unique_observed_identities", None)
    measurement.assets.pop("unique_assets_observed", None)
    # A recovered transaction can retain a sanitized reason without exposing SQL or sensitive parameters.
    state.comparison = {**state.comparison, "replay_diagnostics": diagnostic}


def advance_application(db: Session, run_id: int, checkpoint: tuple[str, int]) -> bool:
    # Cursor advancement shares the Asset transaction; both effects survive or neither does.
    state = db.get_one(StagedDiscovery, run_id)
    field = (
        "observation_cursor" if checkpoint[0] == "observation" else "enumeration_cursor"
    )
    if checkpoint[0].startswith("enumeration:"):
        _, epoch, start = checkpoint[0].split(":")
        if int(epoch) != state.epoch:
            raise ConnectorDiscoveryError()
        if state.enumeration_cursor >= checkpoint[1]:
            return False
        if int(start) != state.enumeration_cursor:
            raise ConnectorDiscoveryError()
        populations = db.scalars(
            select(StagedPopulation)
            .where(
                StagedPopulation.run_id == run_id,
                StagedPopulation.epoch == state.epoch,
                StagedPopulation.id > int(start),
                StagedPopulation.id <= checkpoint[1],
            )
            .order_by(StagedPopulation.id)
            .limit(101)
        ).all()
        if (
            not populations
            or populations[-1].id != checkpoint[1]
            or len(populations) > 100
        ):
            raise ConnectorDiscoveryError()
        from app.unity_catalog.sync.enumeration_replay import (
            compatible,
            withheld_populations,
        )

        pinned = db.get_one(SourceSystemSyncRun, run_id).performance_settings or {}
        count_limit = pinned.get("enumeration_replay_count", 1)
        if (
            not isinstance(count_limit, int)
            or isinstance(count_limit, bool)
            or not 1 <= count_limit <= 100
            or len(populations) > count_limit
        ):
            raise ConnectorDiscoveryError()
        # A catalog-local prefix cannot cross an authority boundary; only the new cross-catalog exception needs a conflict recheck.
        crosses_catalogs = any(
            pop.catalog != populations[0].catalog for pop in populations
        )
        compact = pinned.get("compact_progress") is True
        withheld = (
            withheld_populations(db, run_id, state.epoch, populations)
            if crosses_catalogs or compact
            else set()
        )
        if any(
            not compatible(
                populations[0],
                pop,
                excluded_catalogs=pinned.get(
                    "enumeration_replay_excluded_catalogs", False
                )
                is True,
                withheld=withheld,
            )
            for pop in populations
        ):
            raise ConnectorDiscoveryError()
        from app.unity_catalog.sync.enumeration_replay import evidence

        # Individual receipt identities survive grouping; effects, receipts and the prefix cursor commit together.
        db.execute(
            insert(StagedFinalizationReceipt),
            [
                dict(
                    run_id=run_id,
                    epoch=state.epoch,
                    stage="application_enumeration",
                    key=f"population:{pop.id}",
                    done=True,
                    payload={
                        "population_id": pop.id,
                        "status": pop.status,
                        **(
                            {
                                "version": 1,
                                "input_hash": state.input_hash,
                                "enumeration": evidence(pop, withheld),
                            }
                            if compact
                            else {}
                        ),
                    },
                )
                for pop in populations
            ],
        )
        coordination_metric("enumeration_receipt_rows", len(populations))
    if getattr(state, field) >= checkpoint[1]:
        return False
    if (db.get_one(SourceSystemSyncRun, run_id).performance_settings or {}).get(
        "compact_progress"
    ) is True:
        run = db.get_one(SourceSystemSyncRun, run_id)
        run.scope_json = {
            **(run.scope_json or {}),
            "enumeration_storage": {
                "version": 1,
                "epoch": state.epoch,
                "input_hash": state.input_hash,
            },
        }
    setattr(state, field, checkpoint[1])
    return True


def cleanup_staging(
    factory: Callable[[], Session],
    before,
    limit: int = 500,
    *,
    run_id: int | None = None,
) -> int:
    # Only completed, terminal work can age out; active and resumable failed discoveries are retained.
    if not 1 <= limit <= 1000:
        raise ValueError("Cleanup limit must be between 1 and 1000")
    with factory() as db, db.begin():
        candidate = db.execute(
            select(StagedDiscovery.run_id, StagedDiscovery.source_id)
            .join(SourceSystemSyncRun, SourceSystemSyncRun.id == StagedDiscovery.run_id)
            .where(
                StagedDiscovery.phase.in_(["finished", "abandoned"]),
                StagedDiscovery.run_id == run_id if run_id is not None else true(),
                StagedDiscovery.updated_at < before,
                SourceSystemSyncRun.status.in_(
                    ["succeeded", "partially_succeeded", "failed", "cancelled"]
                ),
            )
            .order_by(StagedDiscovery.run_id)
            .limit(1)
        ).first()
        if candidate is None:
            return 0
        if (
            db.scalar(
                select(SourceSystem.id)
                .where(SourceSystem.id == candidate.source_id)
                .with_for_update(skip_locked=True)
            )
            is None
        ):
            return 0
        run = db.scalar(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.id == candidate.run_id)
            .with_for_update(skip_locked=True)
        )
        state = db.get(StagedDiscovery, candidate.run_id)
        if (
            run is None
            or state is None
            or not (
                (
                    state.phase == "finished"
                    and run.status in {"succeeded", "partially_succeeded"}
                )
                or (
                    state.phase == "abandoned" and run.status in {"failed", "cancelled"}
                )
            )
        ):
            return 0
        for model in (
            # Child work also needs bounded deletion; otherwise deleting the state cascades across every catalog.
            StagedCatalogWork,
            StagedFinalizationReceipt,
            StagedChange,
            StagedConflict,
            StagedObservation,
            StagedPage,
            StagedPopulation,
        ):
            # Follow retained-run indexes so bounded cleanup does not walk older inventories.
            order = (
                (model.epoch, model.key)
                if model is StagedChange or model is StagedConflict
                else (model.epoch, model.id)
                if model is StagedObservation
                else (model.id,)
            )
            identifiers = list(
                db.scalars(
                    select(model.id)
                    .where(
                        model.run_id == run.id,
                        *(
                            [text("stage <> 'application_enumeration'")]
                            if model is StagedFinalizationReceipt
                            and state.phase == "finished"
                            and (run.scope_json or {}).get("enumeration_storage")
                            else []
                        ),
                    )
                    .order_by(*order)
                    .limit(limit)
                )
            )
            if identifiers:
                db.execute(delete(model).where(model.id.in_(identifiers)))
                return len(identifiers)
        if state.phase == "finished":
            # Copy completion evidence atomically before deleting its bulky staging; publication remains generation-qualified after retention.
            from app.audit.scan_activity import scan_activity
            from app.unity_catalog.sync.generation_coverage import completion_receipt

            with scan_activity(db):
                run.scope_json = {
                    **(run.scope_json or {}),
                    "unity_finalization_receipt": completion_receipt(run, state),
                }
        db.delete(state)
        return 1


def manage_retained_staging(
    factory: Callable[[], Session], run_id: int, *, resume: bool
) -> None:
    # Trusted maintenance explicitly resumes or relinquishes terminal work, never a live owner's checkpoint.
    from app.audit.context import AuditContext, bind_audit_context
    from app.external_applications.scan_service import authorize_execution

    with factory() as db, db.begin():
        bind_audit_context(db, AuditContext.for_system("internal-maintenance"))
        source_id = db.scalar(
            select(StagedDiscovery.source_id).where(StagedDiscovery.run_id == run_id)
        )
        if source_id is None:
            raise ValueError("No retained Unity staging for this run")
        db.scalar(
            select(SourceSystem.id)
            .where(SourceSystem.id == source_id)
            .with_for_update()
        )
        run = db.scalar(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.id == run_id)
            .with_for_update()
        )
        state = db.get_one(StagedDiscovery, run_id)
        if (
            run is None
            or run.status not in {"failed", "cancelled"}
            or state.phase in {"finished", "abandoned"}
        ):
            raise ValueError(
                "Only retained terminal work can be resumed or explicitly abandoned"
            )
        if resume:
            # Existing application authority stays a live veto; claim and page guards revalidate all other inputs.
            authorize_execution(db, run.id)
            if (
                db.scalar(
                    select(SourceSystemSyncRun.id)
                    .where(
                        SourceSystemSyncRun.source_system_id == source_id,
                        SourceSystemSyncRun.id != run.id,
                        SourceSystemSyncRun.status.in_(["queued", "running"]),
                    )
                    .limit(1)
                )
                is not None
            ):
                raise ValueError("Another scan already owns this source")
            if (
                db.scalar(
                    select(SourceSystemSyncRun.id)
                    .where(
                        SourceSystemSyncRun.source_system_id == source_id,
                        SourceSystemSyncRun.id != run.id,
                        SourceSystemSyncRun.execution_generation
                        > run.execution_generation,
                    )
                    .limit(1)
                )
                is not None
            ):
                # A newer owner's metadata must never be overwritten by an older retained observation stream.
                raise ValueError(
                    "Another scan has executed since this retained run; abandon it and start a new scan"
                )
            source = db.get_one(SourceSystem, source_id)
            source.execution_generation += 1
            run.status, run.completed_at, run.lease_token, run.lease_expires_at = (
                "queued",
                None,
                None,
                None,
            )
            run.error_code = run.error_message = None
            record_activity(
                run, "queued", "Retained Unity work explicitly queued for recovery."
            )
        else:
            # Recoverability is revoked explicitly before age-based deletion becomes eligible.
            state.phase = "abandoned"
            record_activity(
                run,
                "failed",
                "Retained Unity staging explicitly abandoned by maintenance; Asset history is preserved.",
            )
