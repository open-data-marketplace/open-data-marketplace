"""Validated run configuration and safe, bounded performance summaries."""

import hashlib
import json
import subprocess
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    JobSettings,
    database_settings,
    job_settings,
    unity_catalog_http_settings,
    unity_staging_settings,
)
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)


@lru_cache(maxsize=1)
def revision() -> str | None:
    # Local checkouts expose their commit; packaged releases can explicitly report unavailable evidence.
    try:
        value = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).parents[3],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return (
            value
            if len(value) == 40 and all(c in "0123456789abcdef" for c in value)
            else None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def digest(value: object) -> str:
    # Names, settings and policy payloads are represented by a stable digest, never copied into metrics.
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


@lru_cache(maxsize=1)
def artifact_digest() -> str:
    # Code content is hashed without paths, credentials or environment files.
    root = Path(__file__).parents[1]
    files = sorted(root.rglob("*.py"))
    checksum = hashlib.sha256()
    for path in files:
        checksum.update(
            str(path.relative_to(root)).encode() + b"\0" + path.read_bytes()
        )
    return checksum.hexdigest()


def pin_configuration(db: Session, run: SourceSystemSyncRun) -> None:
    # Connection edits already require an idle source; a queued job pins operator defaults before execution.
    if run.performance_settings is not None:
        return
    source = db.get(SourceSystem, run.source_system_id)
    if source is None or source.source_type not in {
        "unity_catalog",
        "databricks_unity_catalog",
    }:
        return
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    if connection is None:
        return
    # A historical persisted job without snapshots must not acquire new grouping semantics when claimed after deployment.
    new_submission = run.id is None
    options = connection.connection_options_json or {}
    settings, jobs = unity_staging_settings(), job_settings()
    database, http = database_settings(), unity_catalog_http_settings()
    group = options.get("quota_group")
    scope = (
        ["group", group]
        if group
        else [
            options.get("protocol", "https"),
            connection.host.lower().rstrip("."),
            connection.port,
        ]
    )
    requested = run.scope_json or {}
    from app.connectors.models import DiscoveryScope
    from app.source_systems.scan_model import ScanPolicy

    requested_scope = DiscoveryScope.model_validate(
        requested.get("requested", requested)
    )
    policy_version = db.scalar(
        select(ScanPolicy.version).where(ScanPolicy.id == run.scan_policy_id)
    )

    # Freeze the staged-only lease at submission; historical jobs retain their existing lease contract.
    pinned_jobs = jobs.model_dump(mode="json")
    if not new_submission:
        pinned_jobs["unity_lease_seconds"] = None
    lease_seconds = (
        jobs.unity_lease_seconds or jobs.stale_run_seconds
        if new_submission
        and requested.get("unity_discovery_mode", jobs.unity_discovery_mode) == "staged"
        and run.job_kind == "sync"
        else jobs.stale_run_seconds
    )
    run.performance_settings = {
        "schema_version": 2,
        "native_schema_batch_size": settings.native_schema_batch_size
        if new_submission
        else 0,
        "defer_column_writes": settings.defer_column_writes
        if new_submission
        else False,
        "source_id": source.id,
        "commit_revision": revision(),
        "code_digest": artifact_digest(),
        "request_rate": options.get("request_starts_per_second")
        or settings.provider_requests_per_second,
        "quota_scope": digest(scope),
        "burst": 1,
        "collection_options_digest": digest(
            {
                key: value
                for key, value in options.items()
                if key not in {"request_starts_per_second", "quota_group"}
            }
        ),
        "include_view_definitions": options.get("include_view_definitions", False),
        "provider_endpoint_digest": digest(
            [
                options.get("protocol", "https"),
                connection.host.lower().rstrip("."),
                connection.port,
            ]
        ),
        "lease_seconds": lease_seconds,
        "effective_heartbeat_seconds": min(
            settings.heartbeat_seconds, lease_seconds / 3
        ),
        "operator_settings": {
            "jobs": pinned_jobs,
            "staging": settings.model_dump(mode="json"),
            "database": database.model_dump(mode="json"),
            "http": http.model_dump(mode="json"),
        },
        "pool_size": database.pool_size,
        "pool_max_overflow": database.max_overflow,
        "select_timeout_ms": database.select_timeout_ms,
        "lock_timeout_seconds": database.lock_timeout_seconds,
        "http_timeout_seconds": jobs.connection_timeout_seconds,
        "http_max_attempts": http.max_attempts,
        "http_retry_max_delay_seconds": http.retry_max_delay_seconds,
        "worker_processes": jobs.worker_processes,
        "global_limit": settings.discovery_global_limit,
        "source_limit": settings.discovery_source_limit,
        "run_limit": settings.discovery_run_limit,
        "discovery_contention_retry_seconds": settings.discovery_contention_retry_seconds,
        "quantum_pages": settings.discovery_quantum_pages,
        "quantum_seconds": settings.discovery_quantum_seconds,
        "quantum_bytes": settings.discovery_quantum_bytes,
        "batch_size": jobs.batch_size,
        "application_batch_size": settings.application_batch_size or jobs.batch_size,
        "application_batch_override": settings.application_batch_size is not None,
        "application_batch_bytes": settings.application_batch_bytes,
        "comparison_batch_size": settings.comparison_batch_size,
        "finalization_batch_size": settings.finalization_batch_size,
        "application_creation_cost": settings.application_creation_cost,
        "compact_progress": settings.compact_progress if new_submission else False,
        "enumeration_replay_count": settings.enumeration_replay_count
        if new_submission
        else 1,
        "enumeration_replay_excluded_catalogs": settings.enumeration_replay_excluded_catalogs
        if new_submission
        else False,
        "enumeration_replay_bytes": settings.enumeration_replay_bytes
        if new_submission
        else 65536,
        "enumeration_replay_seconds": settings.enumeration_replay_seconds
        if new_submission
        else 0.25,
        "table_page_size": 50,
        "namespace_page_size": 100,
        "mode": requested.get("unity_discovery_mode", jobs.unity_discovery_mode),
        "quota_enforced": requested.get(
            "unity_discovery_mode", jobs.unity_discovery_mode
        )
        == "staged",
        "job_kind": run.job_kind,
        "comparison_mode": settings.comparison_mode,
        "application_mode": settings.application_mode,
        "concurrent_catalogs": settings.concurrent_catalogs,
        "policy_id": run.scan_policy_id,
        "policy_version": policy_version,
        "scan_flags": {
            key: value
            for key, value in requested_scope.model_dump(mode="json").items()
            if key.startswith("include_")
        },
        "policy_digest": digest(run.mapping_snapshot),
        "scope_digest": digest(requested.get("requested", requested)),
        "lineage_digest": digest(run.lineage_snapshot),
        "heartbeat_seconds": settings.heartbeat_seconds,
        "progress_seconds": settings.progress_seconds,
    }


class PerformancePhase(BaseModel):
    # Phase durations are summed inclusive worker durations, not wall-clock percentages.
    name: str
    seconds: float


class ScanPerformanceRead(BaseModel):
    schema_version: int = 2
    elapsed_seconds: float | None = None
    execution_seconds: float | None = None
    queue_seconds: float | None = None
    worker_seconds: float | None = None
    quota_seconds: float | None = None
    cooldown_seconds: float | None = None
    quota_database_seconds: float | None = None
    scheduling_wait_upper_bound_seconds: float | None = None
    effective_request_rate_min: float | None = None
    effective_request_rate_max: float | None = None
    http_seconds: float | None = None
    requests: int | None = None
    response_bytes: int | None = None
    retries: int | None = None
    sql_executions: int | None = None
    sql_seconds: float | None = None
    commits: int | None = None
    commit_seconds: float | None = None
    phases: list[PerformancePhase] = []
    settings: dict[str, JsonValue] | None = None
    updated_at: str | None = None
    availability: str = "unavailable"


def staged_lease_seconds(db: Session, run_id: int, jobs: JobSettings) -> int:
    # A compact immutable projection makes takeover use the submitted Unity lease, not a new operator setting.
    override = db.scalar(
        select(
            SourceSystemSyncRun.performance_settings["operator_settings"]["jobs"][
                "unity_lease_seconds"
            ].as_integer()
        ).where(SourceSystemSyncRun.id == run_id)
    )
    if override is None:
        # Old runs and unconfigured deployments retain the existing generic lease, including test/operator overrides.
        return jobs.stale_run_seconds
    validated = JobSettings(unity_lease_seconds=override)
    assert validated.unity_lease_seconds is not None
    return validated.unity_lease_seconds


def read_performance(db: Session, run: SourceSystemSyncRun) -> ScanPerformanceRead:
    # Only the caller's already-authorized run is read; no raw payload, token or SQL text is returned.
    from app.source_systems.execution_lease import database_now
    from app.source_systems.telemetry_model import ScanTelemetryRecord
    from app.source_systems.telemetry_store import combine

    rows = list(
        db.scalars(
            select(ScanTelemetryRecord.summary).where(
                ScanTelemetryRecord.run_id == run.id
            )
        )
    )
    result = ScanPerformanceRead(settings=run.performance_settings)
    result.elapsed_seconds = max(
        0, ((run.completed_at or database_now(db)) - run.created_at).total_seconds()
    )
    if run.started_at is not None:
        result.queue_seconds = max(0, (run.started_at - run.created_at).total_seconds())
        result.execution_seconds = max(
            0, ((run.completed_at or database_now(db)) - run.started_at).total_seconds()
        )
    if not rows:
        return result
    roles: dict[str, object] = {}
    for row in rows:
        combine(roles, row.get("roles", {}))
    data: dict[str, object] = {}
    for role in ("scanner", "heartbeat", "claim"):
        combine(data, roles.get(role, {}))
    # JSON aggregates originate solely from our fixed metric writer, not caller payloads.
    numbers = json.loads(json.dumps(data))
    database, coordination = (
        numbers.get("database", {}),
        numbers.get("coordination", {}),
    )
    remote = numbers.get("remote", {}).values()
    result.worker_seconds = numbers.get("worker_seconds")
    result.effective_request_rate_min = coordination.get("min_effective_request_rate")
    result.effective_request_rate_max = coordination.get("max_effective_request_rate")
    result.quota_seconds = coordination.get("quota_wait_inclusive_seconds")
    result.cooldown_seconds = coordination.get("provider_cooldown_seconds")
    result.quota_database_seconds = coordination.get("quota_database_seconds")
    result.scheduling_wait_upper_bound_seconds = coordination.get(
        "scheduling_wait_upper_bound_seconds"
    )
    if remote:
        result.http_seconds = sum(v["seconds"] for v in remote)
        result.requests = sum(v["requests"] for v in remote)
        result.response_bytes = sum(v["bytes"] for v in remote)
        result.retries = sum(v["retries"] for v in remote)
    result.sql_executions = int(database["queries"]) if "queries" in database else None
    result.sql_seconds = database.get("query_seconds")
    result.commits = int(database["commits"]) if "commits" in database else None
    result.commit_seconds = database.get("commit_seconds")
    result.phases = [
        PerformancePhase(name=k, seconds=v["seconds"])
        for k, v in numbers.get("phases", {}).items()
    ]
    result.updated_at = max(str(row.get("captured_at", "")) for row in rows)
    result.availability = (
        "partial; periodic best-effort samples, last interval may be unavailable"
    )
    return result
