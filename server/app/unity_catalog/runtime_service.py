"""Apply one complete runtime window additively, with a fenced, atomic checkpoint."""

import json
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.relationship_service import validate_relationship
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.core.credentials import decrypt_password
from app.source_systems.connection_identity import configuration_key
from app.source_systems.execution_lease import LeaseLost, ScanCancelled
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.lineage_service import accepted_endpoint, eligible
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.mapping import qualified_name
from app.unity_catalog.lineage.runtime import MESSAGES, RuntimeLineageSqlClient
from app.unity_catalog.runtime_model import (
    RuntimeLineageCheckpoint,
    RuntimeLineageWindow,
)
from app.unity_catalog.runtime_schemas import RuntimeLineageOutcome
from app.unity_catalog.statement_client import RuntimeQueryError

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext

PROVIDER = "databricks_runtime_table_lineage"


def scope_key(context: "RunContext") -> str:
    # A restricted/delegated scope cannot advance the checkpoint of a broader published scope.
    value = [
        context.connection_key,
        context.source_id,
        context.scope.model_dump(mode="json"),
        context.evaluation.settings.model_dump(mode="json"),
        context.evaluation.delegation.model_dump(mode="json")
        if context.evaluation.delegation
        else None,
    ]
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def window(db: Session, context: "RunContext") -> RuntimeLineageWindow:
    # First imports cover the previous day; subsequent runs catch up one day at a time with ten-minute overlap.
    state = db.get(RuntimeLineageWindow, context.run_id)
    if state is not None:
        return state
    key = scope_key(context)
    checkpoint = db.get(RuntimeLineageCheckpoint, (context.source_id, key))
    ceiling = context.started_at - timedelta(minutes=5)
    start = (
        checkpoint.completed_through - timedelta(minutes=10)
        if checkpoint
        else ceiling - timedelta(days=1)
    )
    pending = db.scalar(
        select(RuntimeLineageWindow)
        .join(
            SourceSystemSyncRun, SourceSystemSyncRun.id == RuntimeLineageWindow.run_id
        )
        .where(
            SourceSystemSyncRun.source_system_id == context.source_id,
            RuntimeLineageWindow.scope_key == key,
            RuntimeLineageWindow.complete.is_(False),
        )
        .order_by(RuntimeLineageWindow.window_start)
        .limit(1)
    )
    finish = min(ceiling, start + timedelta(days=1))
    if pending is not None and (
        checkpoint is None or pending.window_end > checkpoint.completed_through
    ):
        # A failed first query must not move the initial lower bound forward on the next scan.
        start, finish = pending.window_start, pending.window_end
    state = RuntimeLineageWindow(
        run_id=context.run_id,
        scope_key=key,
        window_start=start,
        window_end=finish,
        complete=False,
    )
    db.add(state)
    db.flush()
    return state


def apply_window(
    db: Session,
    context: "RunContext",
    rows: list[list[str | None]],
    state: RuntimeLineageWindow,
    outcome: RuntimeLineageOutcome,
) -> None:
    # Caller holds the live Source/run fence; all observations and the cursor commit together or not at all.
    db.info["scan_evaluation"] = context.evaluation
    source = db.get_one(SourceSystem, context.source_id)
    locators = {
        qualified_name(
            context.source_code, *[str(value) for value in row[offset : offset + 3]]
        )
        for row in rows
        for offset in (0, 3)
        if all(isinstance(v, str) and v for v in row[offset : offset + 3])
    }
    candidates = list(
        db.scalars(
            select(Asset).where(
                Asset.source_system_id == context.source_id,
                Asset.external_qualified_name.in_(locators),
                accepted_endpoint(context)
                if context.discovery_mode == "staged"
                else true(),
            )
        )
    )
    by_name: dict[str, list[Asset]] = {}
    for asset in candidates:
        if (
            asset.external_qualified_name
            and asset.asset_type.code in {"table", "view"}
            and eligible(asset, source, context)
        ):
            by_name.setdefault(asset.external_qualified_name, []).append(asset)
    kind = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    if kind is None:
        raise RuntimeQueryError("query_failed")
    seen: set[str] = set()
    scopes: list[ContributionScope] = []
    now = datetime.now(UTC).replace(tzinfo=None)
    for row in rows:
        if len(row) != 7 or any(not isinstance(v, str) or not v for v in row):
            raise RuntimeQueryError("incomplete_results")
        try:
            event_time = datetime.fromisoformat(str(row[6]).replace("Z", "+00:00"))
            if event_time.tzinfo is not None:
                event_time = event_time.astimezone(UTC).replace(tzinfo=None)
            if not state.window_start <= event_time < state.window_end:
                raise ValueError()
        except ValueError:
            raise RuntimeQueryError("incomplete_results") from None
        upstream_name, downstream_name = (
            qualified_name(
                context.source_code, *[str(value) for value in row[offset : offset + 3]]
            )
            for offset in (0, 3)
        )
        pair = [by_name.get(name, []) for name in (upstream_name, downstream_name)]
        if any(len(items) != 1 for items in pair):
            outcome.unresolved_endpoints += 1
            continue
        up, down = pair[0][0], pair[1][0]
        if up.id == down.id:
            continue
        # Event time plus immutable endpoint identities deduplicates repeated rows and overlapping windows.
        key = sha256(
            json.dumps([up.id, down.id, event_time.isoformat()]).encode()
        ).hexdigest()
        if key in seen:
            outcome.observations_deduplicated += 1
            continue
        seen.add(key)
        scopes.extend(
            ContributionScope(CS.DATA_ASSET, a.resolve_domain_id()) for a in (up, down)
        )
        evidence = db.scalar(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == context.source_id,
                SourceLineageObservation.provider == PROVIDER,
                SourceLineageObservation.observation_key == key,
            )
        )
        if evidence is not None:
            outcome.observations_deduplicated += 1
            continue
        edge = db.scalar(
            select(AssetRelationship).where(
                AssetRelationship.relationship_type_id == kind.id,
                AssetRelationship.source_asset_id == up.id,
                AssetRelationship.target_asset_id == down.id,
            )
        )
        if edge is None:
            validate_relationship(kind, up, down)
            edge = AssetRelationship(
                relationship_type_id=kind.id,
                source_asset_id=up.id,
                target_asset_id=down.id,
                metadata_json={
                    "origin": "source_lineage",
                    "source_system_id": context.source_id,
                },
            )
            db.add(edge)
            db.flush()
            outcome.relationships_created += 1
        else:
            outcome.relationships_refreshed += 1
        db.add(
            SourceLineageObservation(
                source_system_id=context.source_id,
                provider=PROVIDER,
                observation_key=key,
                relationship_id=edge.id,
                upstream_asset_id=up.id,
                downstream_asset_id=down.id,
                first_seen_at=now,
                last_seen_at=now,
                first_run_id=context.run_id,
                last_run_id=context.run_id,
                scan_policy_id=context.scan_policy_id,
                coverage="complete",
                evidence="Observed Databricks table-level runtime data flow.",
                policy_snapshot=context.evaluation.delegation.model_dump(mode="json")
                if context.evaluation.delegation
                else None,
            )
        )
        db.flush()
    if scopes:
        require_background_contribution(db, CA.RELATIONSHIPS, scopes)
    # Source fencing serializes cursor updates even if an older window is replayed after a retry.
    checkpoint = db.get(RuntimeLineageCheckpoint, (context.source_id, state.scope_key))
    if checkpoint is None:
        db.add(
            RuntimeLineageCheckpoint(
                source_system_id=context.source_id,
                scope_key=state.scope_key,
                completed_through=state.window_end,
            )
        )
    else:
        checkpoint.completed_through = max(
            checkpoint.completed_through, state.window_end
        )
    state.complete = True


def collect_runtime_lineage(
    context: "RunContext",
    factory: Callable[[], Session],
    *,
    is_cancelled: Callable[[], bool],
    require_owner: Callable[[], None],
    metadata_complete: bool,
) -> None:
    # Optional SQL collection runs after metadata import, independently of declared lineage settings/outcomes.
    from app.source_systems.sync_service import _running

    options = context.configuration.connection_options_json
    if (
        context.job_kind == "discovery"
        or not isinstance(options, UnityCatalogConnectionOptions)
        or not options.import_runtime_lineage
    ):
        return
    outcome = RuntimeLineageOutcome(
        provider=PROVIDER, label="Databricks runtime table lineage", status="partial"
    )
    try:
        if not metadata_complete:
            raise RuntimeQueryError("incomplete_results")
        with factory() as db, db.begin():
            _running(db, context.run_id, context.lease)
            state = window(db, context)
            if state.complete:
                return
            start, end = state.window_start, state.window_end
            outcome.window_start, outcome.window_end = (
                start.isoformat(),
                end.isoformat(),
            )
            connection = db.scalar(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == context.source_id
                )
            )
            source = db.get_one(SourceSystem, context.source_id)
            if (
                connection is None
                or configuration_key(source, connection) != context.connection_key
            ):
                raise RuntimeQueryError("query_failed")
            ciphertext = connection.encrypted_password
        if not ciphertext:
            raise RuntimeQueryError("authentication_failed")

        def cancelled() -> bool:
            # SQL polling renews/checks the existing ownership fence before each remote unit.
            require_owner()
            return is_cancelled()

        with closing(
            RuntimeLineageSqlClient(
                context.configuration.host,
                context.configuration.port,
                decrypt_password(ciphertext),
                options,
                is_cancelled=cancelled,
            )
        ) as client:
            rows = client.query(start, end)
        require_owner()
        if is_cancelled():
            raise ScanCancelled()
        with factory() as db, db.begin():
            run = _running(db, context.run_id, context.lease)
            state = db.get_one(RuntimeLineageWindow, context.run_id)
            if state.complete:
                return
            outcome.observations_fetched = len(rows)
            apply_window(db, context, rows, state, outcome)
            # A complete empty window advances coverage but never removes any retained relationship.
            outcome.status, outcome.complete = "success", True
            run.runtime_lineage_result = outcome.model_dump(mode="json")
    except (LeaseLost, ScanCancelled):
        raise
    except Exception as error:
        # Metadata and earlier lineage remain committed; failed windows retain their cursor for retry.
        code = error.code if isinstance(error, RuntimeQueryError) else "query_failed"
        outcome.status, outcome.complete, outcome.errors = "error", False, 1
        outcome.relationships_created = outcome.relationships_refreshed = 0
        outcome.diagnostics = [code, *MESSAGES[code]]
        with factory() as db, db.begin():
            run = _running(db, context.run_id, context.lease)
            committed = db.get(RuntimeLineageWindow, context.run_id)
            # A lost commit acknowledgement cannot relabel an atomically completed window as failed.
            if committed is not None and committed.complete:
                return
            run.runtime_lineage_result = outcome.model_dump(mode="json")
