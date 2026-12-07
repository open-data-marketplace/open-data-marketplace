"""Run independently selected lineage mechanisms through the shared Source worker."""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.lineage import FileLineageProvider
from app.core.credentials import decrypt_password
from app.source_systems.connection_identity import configuration_key
from app.source_systems.execution_lease import LeaseLost, ScanCancelled
from app.source_systems.lineage_schemas import LineageOutcome, SourceLineageSettings
from app.source_systems.lineage_service import collect_lineage
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.progress import record_activity
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.lineage.rest import UnityDependencyLineageProvider
from app.unity_catalog.sql_warehouse.schemas import SqlWarehouseOutcome

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext


def execute(
    context: "RunContext",
    factory: Callable[[], Session],
    require_owner: Callable[[], None],
    is_cancelled: Callable[[], bool],
) -> None:
    # Existing Assets, published mappings and worker fencing are shared; structural scans are never invoked here.
    from app.source_systems.sync_service import _running

    options = context.configuration.connection_options_json
    if not isinstance(options, UnityCatalogConnectionOptions):
        raise ValueError("Unity Catalog lineage configuration is required")
    settings = SourceLineageSettings.model_validate(context.lineage_snapshot or {})
    if not settings.import_lineage and not options.import_runtime_lineage:
        raise ValueError("Enable a lineage extraction mechanism before running lineage")

    def check() -> bool:
        # Remote polls obey the same cancellation and ownership boundaries as all Source jobs.
        require_owner()
        if is_cancelled():
            raise ScanCancelled()
        return False

    if settings.import_lineage:
        if settings.fixture is not None:
            # Explicit fixtures remain a separate evidence provider, never a claim of native support.
            collect_lineage(
                context,
                None,
                factory,
                metadata_complete=True,
                is_cancelled=check,
                require_owner=require_owner,
                adapter=FileLineageProvider(settings.fixture),
            )
        else:
            with factory() as db:
                stored = db.scalar(
                    select(SourceSystemConnection).where(
                        SourceSystemConnection.source_system_id == context.source_id
                    )
                )
                source = db.get_one(SourceSystem, context.source_id)
                if (
                    stored is None
                    or configuration_key(source, stored) != context.connection_key
                ):
                    raise LeaseLost()
                token = (
                    decrypt_password(stored.encrypted_password).get_secret_value()
                    if stored.encrypted_password
                    else ""
                )
            with closing(
                UnityCatalogRestClient(
                    context.configuration.host,
                    context.configuration.port,
                    token,
                    timeout_seconds=10,
                    protocol=options.protocol,
                    authentication=options.authentication,
                    is_cancelled=check,
                )
            ) as client:
                collect_lineage(
                    context,
                    None,
                    factory,
                    metadata_complete=True,
                    is_cancelled=check,
                    require_owner=require_owner,
                    adapter=UnityDependencyLineageProvider(
                        client, context.source_code, {}
                    ),
                )
    if options.import_runtime_lineage:
        # SQL lineage uses the generic execution client and independently selected table/column adapters.
        from app.unity_catalog.extraction_service import execute as execute_phases

        execute_phases(context, None, factory, require_owner, check, lineage_only=True)
    check()
    with factory() as db, db.begin():
        run = _running(db, context.run_id, context.lease)
        statuses = []
        saved_declared_lineage = False
        if settings.import_lineage:
            declared = LineageOutcome.model_validate(run.lineage_result or {})
            statuses.append(declared.status == "success")
            run.relationships_created += declared.relationships_created
            # Committed edges or refreshed evidence count as work even if coverage failed.
            saved_declared_lineage = bool(
                declared.relationships_created or declared.relationships_refreshed
            )
        if options.import_runtime_lineage:
            phases = SqlWarehouseOutcome.model_validate(
                run.sql_warehouse_result or {}
            ).phases
            statuses.extend(
                p.status == "succeeded" for p in phases if p.status != "disabled"
            )
        db.info["scan_terminal"] = True
        run.status = (
            "succeeded"
            if all(statuses)
            else "partially_succeeded"
            if any(statuses) or saved_declared_lineage
            else "failed"
        )
        if not all(statuses):
            # Grouped history explains capability/permission gaps without retaining per-object error messages.
            from app.source_systems.scan_history import (
                add_diagnostic,
                ensure_scan_operation,
            )

            run.error_code = "lineage_incomplete"
            run.error_message = "Some lineage mechanisms could not complete. Review lineage results, source capabilities and permissions."
            add_diagnostic(
                db,
                ensure_scan_operation(db, run),
                "read_metadata",
                "warning",
                "lineage_incomplete",
                1,
            )
        run.completed_at = run.heartbeat_at = datetime.now(UTC).replace(tzinfo=None)
        record_activity(
            run,
            "completed",
            "Lineage extraction completed; review each mechanism's coverage.",
        )
