"""Shared fenced phase execution for independent Unity metadata extractors."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from typing import TYPE_CHECKING

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorError
from app.core.credentials import decrypt_password
from app.source_systems.connection_identity import configuration_key
from app.source_systems.execution_lease import LeaseLost, ScanCancelled, retry_unit
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.progress import record_activity
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    validate_runtime_host,
)
from app.unity_catalog.runtime_sql import RuntimeQueryError
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.sql_warehouse.connector import DatabricksSqlWarehouseConnector
from app.unity_catalog.sql_warehouse.model import (
    DatabricksAuditEvent,
    SqlExtractionCheckpoint,
    SqlExtractionPhase,
)
from app.unity_catalog.sql_warehouse.persistence import (
    asset_index,
    audit,
    enrich,
    fingerprint,
)
from app.unity_catalog.sql_warehouse.schemas import SqlPhaseOutcome, SqlWarehouseOutcome

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector


@contextmanager
def warehouse_slot(factory: Callable[[], Session], key: str, check: Callable[[], None]):
    # A session advisory lock serializes this warehouse across Sources without holding an open transaction during SQL.
    number = int(fingerprint(key)[:15], 16)
    with factory() as session:
        engine = session.get_bind().engine
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        deadline = monotonic() + 300
        while not connection.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": number}
        ):
            check()
            if monotonic() > deadline:
                raise RuntimeQueryError("timeout")
            sleep(0.2)
        try:
            yield
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": number})


def execute(
    context: "RunContext",
    rest: "UnityCatalogMetadataConnector | None",
    factory: Callable[[], Session],
    require_owner: Callable[[], None],
    is_cancelled: Callable[[], bool],
    *,
    lineage_only: bool = False,
) -> None:
    # Every saved outcome uses the same owner fence as REST; external I/O occurs outside write transactions.
    from app.source_systems.sync_service import _running

    options = context.configuration.connection_options_json
    if not isinstance(options, UnityCatalogConnectionOptions) or not (
        options.import_runtime_lineage
        if lineage_only
        else options.sql_enrichment_enabled
    ):
        raise ValueError("Enable SQL Warehouse enrichment before extraction")
    validate_runtime_host(context.configuration.host, options)

    def check() -> None:
        # Long polls and page boundaries honor user cancellation and current worker ownership.
        require_owner()
        if is_cancelled():
            raise ScanCancelled()

    with factory() as db:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == context.source_id
            )
        )
        if connection is None or not connection.encrypted_password:
            raise RuntimeQueryError("authentication_failed")
        if (
            configuration_key(db.get_one(SourceSystem, context.source_id), connection)
            != context.connection_key
        ):
            raise LeaseLost()
        token = decrypt_password(connection.encrypted_password)
        index = asset_index(db, context, kinds=("catalog",))
        catalogs = sorted({context.policy.scope_root(name) for name in index})
    # The existing context includes published mappings and delegated exclusions; no eligible roots means no metadata queries.
    client = DatabricksSqlClient(
        context.configuration.host,
        context.configuration.port,
        token,
        options,
        is_cancelled=lambda: check() or False,
        timeout_seconds=options.sql_statement_timeout_seconds,
    )
    from app.connectors import create_default_registry

    connector = create_default_registry().create(
        "databricks_sql_warehouse",
        client=client,
        maximum_rows=options.sql_maximum_rows,
        timeout_seconds=options.sql_statement_timeout_seconds,
    )
    if not isinstance(connector, DatabricksSqlWarehouseConnector):
        client.close()
        raise ValueError("SQL Warehouse connector is unavailable")
    from app.unity_catalog.lineage.sql import DatabricksSqlLineageAdapter

    lineage_adapter = (
        DatabricksSqlLineageAdapter(
            client,
            maximum_rows=options.sql_maximum_rows,
            timeout_seconds=options.sql_statement_timeout_seconds,
        )
        if lineage_only
        else None
    )
    phases = ["context"]
    if not lineage_only and options.sql_structural_metadata:
        phases += ["catalogs", "schemata", "tables", "columns", "volumes"]
    if not lineage_only and options.sql_view_definitions:
        phases += ["views"]
    if not lineage_only and options.sql_constraints:
        phases += ["table_constraints", "key_column_usage", "referential_constraints"]
    if not lineage_only and options.sql_tags:
        phases += ["catalog_tags", "schema_tags", "table_tags", "column_tags"]
    if not lineage_only and options.sql_privileges:
        phases += ["catalog_privileges", "schema_privileges", "table_privileges"]
    if lineage_only and options.sql_table_lineage:
        phases += ["table_lineage"]
    if lineage_only and options.sql_column_lineage:
        phases += ["column_lineage"]
    if not lineage_only and options.sql_audit:
        phases += ["audit"]
    key = fingerprint(
        [
            context.connection_key,
            context.scan_policy_id,
            [
                context.evaluation.settings.model_dump(mode="json"),
                context.evaluation.delegation.model_dump(mode="json")
                if context.evaluation.delegation
                else None,
            ],
            context.scope.model_dump(mode="json"),
        ]
    )
    outcome = SqlWarehouseOutcome()
    try:
        with warehouse_slot(
            factory,
            context.configuration.host.lower().rstrip(".")
            + ":"
            + str(options.sql_warehouse_id).lower(),
            check,
        ):
            for phase in phases:
                check()
                if phase != "context" and not catalogs:
                    # No eligible REST roots means no historical query occurred and therefore no checkpoint may advance.
                    result = SqlPhaseOutcome(
                        phase=phase,
                        status="disabled",
                        message="No eligible REST-discovered catalogs. Publish mappings and run metadata scanning before SQL enrichment.",
                    )
                    outcome.phases.append(result)
                    continue
                started = monotonic()
                with factory() as db, db.begin():
                    run = _running(db, context.run_id, context.lease)
                    record_activity(
                        run,
                        "reading",
                        "Reading Databricks SQL metadata: " + phase + ".",
                    )
                    receipt = db.get(SqlExtractionPhase, (context.run_id, phase))
                    if (
                        receipt is not None
                        and receipt.outcome
                        and receipt.outcome.get("status") == "succeeded"
                    ):
                        outcome.phases.append(
                            SqlPhaseOutcome.model_validate(receipt.outcome)
                        )
                        continue
                    if receipt is None:
                        receipt = SqlExtractionPhase(
                            run_id=context.run_id, phase=phase, scope_key=key
                        )
                        db.add(receipt)
                        if phase in {"table_lineage", "column_lineage", "audit"}:
                            checkpoint = db.get(
                                SqlExtractionCheckpoint, (context.source_id, key, phase)
                            )
                            end = context.started_at - timedelta(minutes=5)
                            start = (
                                checkpoint.completed_through - timedelta(minutes=10)
                                if checkpoint
                                else end
                                - timedelta(
                                    days=options.sql_audit_lookback_days
                                    if phase == "audit"
                                    else options.sql_lineage_lookback_days
                                )
                            )
                            # Retrying an incomplete window must preserve its original lower bound, even on a later job.
                            pending = db.scalar(
                                select(SqlExtractionPhase)
                                .join(SourceSystemSyncRun)
                                .where(
                                    SourceSystemSyncRun.source_system_id
                                    == context.source_id,
                                    SqlExtractionPhase.phase == phase,
                                    SqlExtractionPhase.scope_key == key,
                                    or_(
                                        SqlExtractionPhase.outcome.is_(None),
                                        SqlExtractionPhase.outcome["status"].as_string()
                                        != "succeeded",
                                    ),
                                )
                                .order_by(SqlExtractionPhase.window_start)
                                .limit(1)
                            )
                            if (
                                pending
                                and pending.window_start
                                and pending.window_end
                                and (
                                    checkpoint is None
                                    or pending.window_end > checkpoint.completed_through
                                )
                            ):
                                start, end = pending.window_start, pending.window_end
                            receipt.window_start, receipt.window_end = (
                                start,
                                end,
                            )
                    start, end = receipt.window_start, receipt.window_end
                result = SqlPhaseOutcome(phase=phase, status="succeeded")
                try:
                    rows = []
                    if phase == "context":
                        rows = connector.context()
                        if len(rows) != 1:
                            raise RuntimeQueryError("query_failed")
                        result.context = {
                            "current_catalog": rows[0].get("current_catalog"),
                            "current_schema": rows[0].get("current_schema"),
                            "execution_identity_fingerprint": fingerprint(
                                rows[0].get("current_user")
                            ),
                        }
                    elif start is not None and end is not None:
                        if lineage_only:
                            assert lineage_adapter is not None
                            read_pages = lineage_adapter.system_pages
                        else:
                            read_pages = connector.system_pages
                        for page in read_pages(
                            phase, start.isoformat(), end.isoformat(), catalogs
                        ):
                            rows.extend(page)
                    else:
                        for catalog in catalogs:
                            for page in connector.information_pages(phase, catalog):
                                rows.extend(page)
                                if len(rows) > options.sql_maximum_rows:
                                    raise DatabricksSqlError("incomplete_results")
                    result.records = len(rows)
                    check()

                    def apply(
                        phase=phase,
                        rows=rows,
                        result=result,
                        start=start,
                        end=end,
                        started=started,
                    ) -> None:
                        # Evidence, receipt and historical cursor commit atomically; an incomplete result cannot advance coverage.
                        with factory() as db, db.begin():
                            run = _running(db, context.run_id, context.lease)
                            state = db.get_one(
                                SqlExtractionPhase, (context.run_id, phase)
                            )
                            if (
                                state.outcome
                                and state.outcome.get("status") == "succeeded"
                            ):
                                return
                            result.matched = result.unresolved = 0
                            if phase in {"table_lineage", "column_lineage"}:
                                assert start is not None and end is not None
                                from app.unity_catalog.lineage.persistence import (
                                    lineage,
                                )

                                lineage(
                                    db,
                                    context,
                                    phase,
                                    rows,
                                    result,
                                    window_start=start,
                                    window_end=end,
                                )
                            elif phase == "audit":
                                assert start is not None and end is not None
                                audit(
                                    db,
                                    context,
                                    rows,
                                    result,
                                    window_start=start,
                                    window_end=end,
                                )
                                db.execute(
                                    delete(DatabricksAuditEvent).where(
                                        DatabricksAuditEvent.source_system_id
                                        == context.source_id,
                                        DatabricksAuditEvent.event_time
                                        < context.started_at
                                        - timedelta(
                                            days=options.sql_audit_retention_days
                                        ),
                                    )
                                )
                            elif phase != "context":
                                enrich(db, context, phase, rows, result)
                            if end is not None:
                                checkpoint = db.get(
                                    SqlExtractionCheckpoint,
                                    (context.source_id, key, phase),
                                )
                                if checkpoint is None:
                                    db.add(
                                        SqlExtractionCheckpoint(
                                            source_system_id=context.source_id,
                                            scope_key=key,
                                            phase=phase,
                                            completed_through=end,
                                        )
                                    )
                                elif end > checkpoint.completed_through:
                                    checkpoint.completed_through = end
                            result.duration_seconds = monotonic() - started
                            state.outcome = result.model_dump(mode="json")
                            run.sql_warehouse_result = SqlWarehouseOutcome(
                                phases=[*outcome.phases, result]
                            ).model_dump(mode="json")

                    retry_unit(context.lease, apply)
                except (RuntimeQueryError, DatabricksSqlError) as error:
                    result.status = (
                        "permission_denied"
                        if error.code == "permission_denied"
                        else "unavailable"
                        if error.code == "unavailable"
                        else "limited"
                        if error.code == "incomplete_results"
                        else "failed"
                    )
                    result.errors = 1
                    result.message = (
                        "SQL metadata "
                        + phase
                        + ": "
                        + error.code
                        + ". Review warehouse permissions, capability availability and extraction limits."
                    )
                    result.duration_seconds = monotonic() - started
                    with factory() as db, db.begin():
                        active_run = _running(db, context.run_id, context.lease)
                        active_run.sql_warehouse_result = SqlWarehouseOutcome(
                            phases=[*outcome.phases, result]
                        ).model_dump(mode="json")
                        # A failed receipt is retained for history, but a later scan may retry it.
                        db.get_one(
                            SqlExtractionPhase, (context.run_id, phase)
                        ).outcome = result.model_dump(mode="json")
                outcome.phases.append(result)
                from app.source_systems.scan_logging import emit_scan

                emit_scan(
                    "scan.sql_phase_completed",
                    phase="read_metadata",
                    sql_phase=phase,
                    status=result.status,
                    rows=result.records,
                    matched=result.matched,
                    seconds=result.duration_seconds,
                )
                if phase == "context" and result.status != "succeeded":
                    # Invalid credentials/warehouse are global prerequisites, not a sequence of optional metadata failures.
                    outcome.phases.extend(
                        SqlPhaseOutcome(
                            phase=name,
                            status="disabled",
                            message="SQL warehouse execution context could not be verified. Test the saved connection before retrying.",
                        )
                        for name in phases[1:]
                    )
                    break
            if (
                not lineage_only
                and options.sql_volume_files
                and outcome.phases[0].status == "succeeded"
            ):
                assert rest is not None
                file_outcomes = extract_files(context, rest, factory, check, options)
                outcome.phases.extend(file_outcomes)
    finally:
        connector.close()
    with factory() as db, db.begin():
        # SQL visibility is additive: never run missing detection or mutate structural observation timestamps.
        run = _running(db, context.run_id, context.lease)
        run.sql_warehouse_result = outcome.model_dump(mode="json")
        if context.job_kind == "sql_enrichment" and not lineage_only:
            db.info["scan_terminal"] = True
            run.status = (
                "failed"
                if outcome.phases[0].status != "succeeded"
                else "partially_succeeded"
                if any(
                    p.status not in {"succeeded", "disabled"} for p in outcome.phases
                )
                else "succeeded"
            )
            from app.source_systems.scan_history import (
                add_diagnostic,
                ensure_scan_operation,
            )

            failed = sum(
                phase.status not in {"succeeded", "disabled"}
                for phase in outcome.phases
            )
            if failed:
                run.error_code = "sql_enrichment_partial"
                run.error_message = "Some SQL enrichment phases could not be completed. Review phase results and permissions."
                add_diagnostic(
                    db,
                    ensure_scan_operation(db, run),
                    "read_metadata",
                    "warning",
                    "sql_enrichment_partial",
                    failed,
                )
            run.completed_at = run.heartbeat_at = datetime.now(UTC).replace(tzinfo=None)
            record_activity(
                run,
                "completed",
                "Databricks SQL enrichment completed; review phase availability and visibility.",
            )


def extract_files(context, rest, factory, check, options):
    # File discovery reuses the existing Asset upsert/containment machinery and never inserts duplicate volumes.
    from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy
    from app.unity_catalog.sql_warehouse.file_persistence import apply_page
    from app.unity_catalog.sql_warehouse.files import DatabricksVolumeFileExtractor

    if not isinstance(context.policy, UnityCatalogSyncPolicy):
        raise ValueError("Unity policy required")
    policy = replace(context.policy, include_volumes=True)
    context = replace(context, policy=policy)
    with factory() as db:
        volumes = [
            a.external_qualified_name
            for a in asset_index(db, context, kinds=("volume",)).values()
            if a.asset_type.code == "volume" and a.external_qualified_name
        ]
    outcomes = []
    for volume in volumes:
        result = SqlPhaseOutcome(
            phase="files_" + fingerprint(volume)[:16], status="succeeded"
        )
        try:
            for page_number, items in enumerate(
                DatabricksVolumeFileExtractor(
                    rest, options.sql_file_maximum_depth, options.sql_file_maximum_files
                ).pages(volume)
            ):
                check()
                applied = retry_unit(
                    context.lease,
                    lambda items=items, page_number=page_number, volume=volume: (
                        apply_page(context, factory, items, volume, page_number)
                    ),
                )
                result.records += len(items)
                result.matched += applied
        except (RuntimeQueryError, DatabricksSqlError) as error:
            result.status = "limited"
            result.errors = 1
            result.message = error.code
        except ConnectorError:
            result.status = "failed"
            result.errors = 1
            result.message = (
                "Volume file listing unavailable; retained file Assets preserved."
            )
        outcomes.append(result)
    return outcomes
