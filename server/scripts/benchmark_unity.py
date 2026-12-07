"""Run and automatically analyze a controlled, exact-validity local Unity rate experiment."""

import argparse
import gzip
import hashlib
import json
import subprocess
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from time import monotonic, sleep, time

import httpx2 as httpx
from sqlalchemy import Connection, select, text

from app.core.database import model_registry as _models  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.source_systems.benchmark_reporting import analyze_run, suite_report
from app.source_systems.model import SourceSystemConnection
from app.source_systems.telemetry import measure_scan
from app.unity_catalog.sync.staging_store import cleanup_staging

QUERIES = {
    # Operational clocks are checked separately; unchanged semantic modification clocks must remain exact.
    "asset_semantic_clocks": "SELECT jsonb_build_array(id,updated_at)::text FROM asset WHERE source_system_id=:source ORDER BY id",
    "assets": "SELECT (to_jsonb(a)-'last_seen_at'-'assignment_resolved_at'-'updated_at')::text FROM asset a WHERE source_system_id=:source ORDER BY id",
    "inventory": "SELECT (to_jsonb(c)-'last_seen_at'-'updated_at'-'discovery_run_id')::text FROM source_discovered_container c WHERE source_system_id=:source ORDER BY id",
    "attributes": "SELECT to_jsonb(v)::text FROM asset_attribute_value v JOIN asset a ON a.id=v.asset_id WHERE a.source_system_id=:source ORDER BY v.id",
    "relationships": "SELECT to_jsonb(r)::text FROM asset_relationship r WHERE EXISTS (SELECT 1 FROM asset a WHERE a.source_system_id=:source AND a.id IN (r.source_asset_id,r.target_asset_id)) ORDER BY r.id",
    "releases": "SELECT to_jsonb(r)::text FROM data_product_release r ORDER BY id",
    "products": "SELECT (to_jsonb(p)-'updated_at'-'compatibility_checked_at')::text FROM data_product p ORDER BY id",
}


def local_provider(host: str) -> bool:
    # Load experiments are restricted to the existing local fixture, never a production provider registration.
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def require_local_provider(db: Connection, source: int) -> None:
    # The saved connection, rather than the Source system's descriptive fields, identifies the load-test destination.
    host = db.scalar(
        select(SourceSystemConnection.host).where(
            SourceSystemConnection.source_system_id == source
        )
    )
    if host is None or not local_provider(host):
        raise ValueError("Only a loopback provider fixture is allowed")


def snapshot(source: int, output: Path) -> dict:
    # Streaming exact normalized rows preserves identities and governance fields without whole-inventory Python memory.
    output.mkdir(parents=True, exist_ok=True)
    results = {}
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='120s'"))
        for name, query in QUERIES.items():
            checksum, count = hashlib.sha256(), 0
            with gzip.open(output / f"{name}.jsonl.gz", "wt") as stream:
                for value in db.execute(
                    text(query).execution_options(yield_per=500), {"source": source}
                ).scalars():
                    stream.write(value + "\n")
                    checksum.update((value + "\n").encode())
                    count += 1
            results[name] = {"rows": count, "sha256": checksum.hexdigest()}
    (output / "manifest.json").write_text(json.dumps(results, indent=2))
    return results


def operational_clocks(source: int, output: Path, run_id: int | None = None) -> None:
    # Stream operational clocks separately; they must advance only for accepted matched observations.
    with engine.connect() as db, db.begin(), gzip.open(output, "wt") as stream:
        db.execute(text("SET TRANSACTION READ ONLY"))
        query = """SELECT a.id,a.last_seen_at,a.assignment_resolved_at,c.matched_asset_id IS NOT NULL
            FROM asset a LEFT JOIN (
                SELECT DISTINCT matched_asset_id FROM source_staged_change WHERE run_id=:run
                    AND category NOT IN ('conflicting','withheld') AND matched_asset_id IS NOT NULL
            ) c ON c.matched_asset_id=a.id
            WHERE source_system_id=:source ORDER BY a.id"""
        for row in db.execute(
            text(query).execution_options(yield_per=500),
            {"source": source, "run": run_id or -1},
        ):
            stream.write(json.dumps(list(row), default=str) + "\n")
        # Inventory clocks include observation/generation bookkeeping; names, links and completeness stay in exact semantic hashes.
        for row in db.execute(
            text(
                "SELECT id,last_seen_at,updated_at,discovery_run_id FROM source_discovered_container WHERE source_system_id=:source ORDER BY id"
            ).execution_options(yield_per=500),
            {"source": source},
        ):
            stream.write(
                json.dumps(
                    ["inventory:" + str(row[0]), row[1], row[2], "inventory", row[3]],
                    default=str,
                )
                + "\n"
            )
        # Product assessment clocks are allowed to advance together, but cannot hide unrelated semantic timestamp changes.
        for row in db.execute(
            text(
                "SELECT id,updated_at,compatibility_checked_at FROM data_product ORDER BY id"
            )
        ):
            stream.write(
                json.dumps(
                    ["product:" + str(row[0]), row[1], row[2], "compatibility"],
                    default=str,
                )
                + "\n"
            )


def validate_operational_clocks(before: Path, after: Path, started_at: str) -> dict:
    # Observation and conservative mapping evaluation may advance operational clocks, never regress them or touch unobserved rows.
    from itertools import zip_longest

    failures = observed = total = 0
    started = datetime.fromisoformat(started_at).replace(tzinfo=None)
    with gzip.open(before, "rt") as left, gzip.open(after, "rt") as right:
        for a, b in zip_longest(left, right):
            total += 1
            if a is None or b is None:
                failures += 1
                continue
            old, new = json.loads(a), json.loads(b)
            invalid = old[0] != new[0]
            if new[3] == "inventory":
                for previous, current in zip(old[1:3], new[1:3], strict=True):
                    previous = datetime.fromisoformat(previous) if previous else None
                    current = datetime.fromisoformat(current) if current else None
                    invalid |= previous is not None and (
                        current is None or current < previous
                    )
                if old[4] is not None:
                    invalid |= new[4] is None or new[4] < old[4]
                failures += int(invalid)
                continue
            if new[3] == "compatibility":
                for previous, current in zip(old[1:3], new[1:3], strict=True):
                    previous = datetime.fromisoformat(previous) if previous else None
                    current = datetime.fromisoformat(current) if current else None
                    invalid |= previous is not None and (
                        current is None or current < previous
                    )
                if old[2] == new[2]:
                    invalid |= old[1] != new[1]
                failures += int(invalid)
                continue
            observed += int(new[3])
            for previous, current in zip(old[1:3], new[1:3], strict=True):
                previous = datetime.fromisoformat(previous) if previous else None
                current = datetime.fromisoformat(current) if current else None
                if new[3]:
                    invalid |= (
                        current is None
                        or current < started
                        or (previous is not None and current < previous)
                    )
                else:
                    invalid |= current != previous
            failures += int(invalid)
    return {
        "passed": failures == 0,
        "rows": total,
        "observed_rows": observed,
        "violations": failures,
        "contract": "accepted matches advance presence and conservative mapping evaluation; other Asset clocks unchanged; inventory clocks/generation monotonic and inventory semantic hashes exact; Product modification advances only with reassessment; none regress",
    }


def staged_digest(run_id: int) -> dict:
    # Accepted fingerprints/identities must match the unchanged reference, including withheld claims.
    checksum, count = hashlib.sha256(), 0
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        for row in db.execute(
            text(
                "SELECT resolved_identity,locator,matched_asset_id,category,reason,fingerprint_version,source_fingerprint FROM source_staged_change WHERE run_id=:run ORDER BY resolved_identity NULLS FIRST,locator,matched_asset_id NULLS FIRST,category,reason,fingerprint_version,source_fingerprint NULLS FIRST"
            ).execution_options(yield_per=500),
            {"run": run_id},
        ):
            checksum.update(
                json.dumps(list(row), separators=(",", ":"), default=str).encode()
            )
            count += 1
    return {
        "specification": "semantic-claims-v2",
        "rows": count,
        "sha256": checksum.hexdigest(),
    }


def archive_staging(run_id: int, output: Path) -> None:
    # Only explicitly authorized terminal run IDs may be retained; original benchmark artifacts and history survive.
    tables = (
        "source_staged_discovery",
        "source_staged_catalog_work",
        "source_staged_population",
        "source_staged_page",
        "source_staged_observation",
        "source_staged_conflict",
        "source_staged_change",
        "source_staged_finalization_receipt",
    )
    output.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='120s'"))
        assert (
            db.scalar(
                text(
                    "SELECT status NOT IN ('queued','running') FROM source_system_sync_run WHERE id=:run"
                ),
                {"run": run_id},
            )
            is True
        )
        for table in tables:
            checksum, count = hashlib.sha256(), 0
            with gzip.open(output / f"{table}.jsonl.gz", "wt") as stream:
                query = f"SELECT (to_jsonb(r)-'token'-'lease_token'-'token_ciphertext')::text FROM {table} r WHERE run_id=:run"
                for value in db.execute(
                    text(query).execution_options(yield_per=500), {"run": run_id}
                ).scalars():
                    stream.write(value + "\n")
                    checksum.update((value + "\n").encode())
                    count += 1
            manifest[table] = {"rows": count, "sha256": checksum.hexdigest()}
    # Validate every compressed artifact before any retention mutation.
    for table, evidence in manifest.items():
        checksum, count = hashlib.sha256(), 0
        with gzip.open(output / f"{table}.jsonl.gz", "rt") as stream:
            for row in stream:
                checksum.update(row.encode())
                count += 1
        assert {"rows": count, "sha256": checksum.hexdigest()} == evidence
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2))
    while cleanup_staging(
        SessionLocal,
        datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=1),
        limit=1000,
        run_id=run_id,
    ):
        pass
    # Failed work remains deliberately recoverable until explicitly abandoned; an archive alone does not release its quota.
    with engine.connect() as db:
        retained = db.scalar(
            text("SELECT count(*) FROM source_staged_discovery WHERE run_id=:run"),
            {"run": run_id},
        )
    if retained:
        raise RuntimeError(
            "Verified archive retained; explicitly abandon terminal work before claiming cleanup completed"
        )


def observe(run_id: int, output: Path) -> dict:
    # The original two-second observer cadence is constant at every tested request rate.
    started = monotonic()
    peak = 0
    pool_peak = 0
    with (
        measure_scan(run_id, role="benchmark_observer") as measurement,
        (output / "observations.jsonl").open("w", buffering=1) as stream,
    ):
        while monotonic() - started < 3600:
            with engine.connect() as db:
                run = dict(
                    db.execute(
                        text(
                            "SELECT id,status,created_at,started_at,completed_at,assets_discovered,assets_created,assets_updated,assets_unchanged,assets_marked_missing FROM source_system_sync_run WHERE id=:run"
                        ),
                        {"run": run_id},
                    )
                    .mappings()
                    .one()
                )
                stage = dict(
                    db.execute(
                        text(
                            "SELECT phase,pages,bytes_reserved FROM source_staged_discovery WHERE run_id=:run"
                        ),
                        {"run": run_id},
                    )
                    .mappings()
                    .one_or_none()
                    or {}
                )
                children = [
                    dict(r)
                    for r in db.execute(
                        text(
                            "SELECT status,count(*) children FROM source_staged_catalog_work WHERE run_id=:run GROUP BY status"
                        ),
                        {"run": run_id},
                    ).mappings()
                ]
                connections = [
                    dict(r)
                    for r in db.execute(
                        text(
                            "SELECT state,wait_event_type,count(*) connections FROM pg_stat_activity WHERE datname=current_database() GROUP BY state,wait_event_type"
                        )
                    ).mappings()
                ]
                active = [
                    dict(r)
                    for r in db.execute(
                        text(
                            "SELECT pid,wait_event_type,wait_event FROM pg_stat_activity WHERE datname=current_database() AND state='active' AND pid<>pg_backend_pid()"
                        )
                    ).mappings()
                ]
            workers = []
            for line in subprocess.check_output(
                ["ps", "-axo", "pid,rss,pcpu,command"], text=True
            ).splitlines():
                if line.strip().endswith("-m scripts.sync_worker"):
                    parts = line.split(None, 3)
                    workers.append(
                        {
                            "pid": int(parts[0]),
                            "rss_kib": int(parts[1]),
                            "cpu_percent": float(parts[2]),
                        }
                    )
            peak = max(peak, max([w["rss_kib"] for w in workers], default=0))
            pool_peak = max(pool_peak, sum(w["rss_kib"] for w in workers))
            stream.write(
                json.dumps(
                    {
                        "at": time(),
                        "run": run,
                        "staging": stage,
                        "children": children,
                        "connections": connections,
                        "active": active,
                        "workers": workers,
                    },
                    default=str,
                )
                + "\n"
            )
            if run["status"] not in {"queued", "running"}:
                result = {
                    "run": run,
                    "peak_worker_rss_kib": peak or None,
                    "peak_pool_rss_kib": pool_peak or None,
                    "observer_seconds": monotonic() - started,
                }
                (output / "result.json").write_text(
                    json.dumps(result, indent=2, default=str)
                )
                (output / "observer-telemetry.json").write_text(
                    json.dumps(measurement.snapshot(), indent=2)
                )
                return result
            sleep(2)
    raise RuntimeError(
        "Bounded scan observation deadline exceeded; no further scans submitted"
    )


def ambient() -> dict:
    # Cluster-wide counters are contextual evidence; resets/background work prevent scanner-only attribution.
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        return {
            "captured_at": datetime.now(UTC).isoformat(),
            "identity": dict(
                db.execute(
                    text(
                        "SELECT current_database() database, current_schema() schema, current_setting('server_version') version"
                    )
                )
                .mappings()
                .one()
            ),
            "wal": dict(
                db.execute(
                    text(
                        "SELECT wal_records,wal_fpi,wal_bytes,stats_reset FROM pg_stat_wal"
                    )
                )
                .mappings()
                .one()
            ),
            "database": dict(
                db.execute(
                    text(
                        "SELECT deadlocks,temp_bytes,blks_read,blks_hit,stats_reset FROM pg_stat_database WHERE datname=current_database()"
                    )
                )
                .mappings()
                .one()
            ),
            "settings": [
                dict(r)
                for r in db.execute(
                    text(
                        "SELECT name,setting FROM pg_settings WHERE name IN ('synchronous_commit','track_io_timing','log_min_duration_statement','max_connections','shared_buffers','work_mem') ORDER BY name"
                    )
                ).mappings()
            ],
            "audit": dict(
                db.execute(
                    text(
                        "SELECT (SELECT count(*) FROM audit_record) records,(SELECT count(*) FROM audit_record_subject) subjects"
                    )
                )
                .mappings()
                .one()
            ),
            "cache_conditions": "No manual cache flush, VACUUM, ANALYZE or statistics reset; automatic scanner statistics refresh remains enabled; rotated rates on the retained fixture.",
        }


def main() -> None:
    # This command explicitly opts into local load; ordinary telemetry never starts scans or changes settings.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=int, required=True)
    parser.add_argument("--reference-run", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--storage-state", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--rates", default="10,25,50")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker-log", type=Path, action="append", default=[])
    parser.add_argument("--baseline-artifact", type=Path, action="append", default=[])
    parser.add_argument("--retain-run", type=int, action="append", default=[])
    args = parser.parse_args()
    suite_started = time()
    rates = [float(v) for v in args.rates.split(",")]
    if (
        not rates
        or any(not 0.1 <= r <= 1000 for r in rates)
        or not 1 <= args.repeats <= 5
    ):
        parser.error(
            "Use validated rates and 1–5 repetitions; repeat conditions when comparing performance"
        )
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Output must be new; existing evidence is never overwritten")
    args.output.mkdir(parents=True, exist_ok=True)
    with engine.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT current_database()='marketplace_test' AND current_schema()='public' AND host(inet_server_addr())='127.0.0.1'"
                )
            )
            is True
        )
        assert (
            db.scalar(
                text(
                    "SELECT source_type IN ('unity_catalog','databricks_unity_catalog') FROM source_system WHERE id=:source"
                ),
                {"source": args.source},
            )
            is True
        )
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM source_system_sync_run WHERE source_system_id=:source AND status IN ('queued','running')"
                ),
                {"source": args.source},
            )
            == 0
        )
        assert (
            db.scalar(
                text(
                    "SELECT source_system_id=:source AND status='succeeded' FROM source_system_sync_run WHERE id=:run"
                ),
                {"source": args.source, "run": args.reference_run},
            )
            is True
        )
        require_local_provider(db, args.source)
    if not args.base_url.startswith("http://127.0.0.1:"):
        parser.error("Only the local benchmark API is allowed")
    auth = json.loads(args.storage_state.read_text())
    cookies = {
        c["name"]: c["value"]
        for c in auth["cookies"]
        if c["name"] == "marketplace_session"
    }
    # No authentication values or provider errors enter artifacts or raised diagnostics.
    client = httpx.Client(
        base_url=args.base_url,
        cookies=cookies,
        headers={"X-Marketplace-CSRF": "1"},
        timeout=40,
    )
    endpoint = f"/api/source-systems/{args.source}"
    response = client.get(endpoint + "/connection")
    assert response.status_code == 200, "Connection read rejected"
    original = response.json()["connection_options_json"]
    if args.baseline_artifact:
        import shutil

        baseline_dir = args.output / "baselines"
        baseline_dir.mkdir()
        for artifact in args.baseline_artifact:
            shutil.copyfile(artifact, baseline_dir / artifact.name)
    reference = snapshot(args.source, args.output / "reference")
    operational_clocks(args.source, args.output / "operational-before.jsonl.gz")
    reference_stage = staged_digest(args.reference_run)
    assert reference_stage["rows"] > 0, (
        "Reference staging must be available for exact provider fingerprint comparison"
    )
    (args.output / "reference-staging.json").write_text(
        json.dumps(reference_stage, indent=2)
    )
    dataset = hashlib.sha256(json.dumps(reference, sort_keys=True).encode()).hexdigest()
    for run_id in args.retain_run:
        assert run_id != args.reference_run, (
            "Keep the reference generation during the experiment"
        )
        with engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT source_system_id=:source FROM source_system_sync_run WHERE id=:run"
                    ),
                    {"source": args.source, "run": run_id},
                )
                is True
            )
        archive_staging(run_id, args.output / f"retained-original-run-{run_id}")
    outcomes = []
    try:
        for repeat in range(args.repeats):
            # Rotate order to distribute warm-cache/background drift rather than grouping all fast rates last.
            for rate in rates[repeat % len(rates) :] + rates[: repeat % len(rates)]:
                options = {**original, "request_starts_per_second": rate}
                response = client.patch(
                    endpoint + "/connection", json={"connection_options_json": options}
                )
                assert response.status_code == 200, (
                    "Rate update rejected; no scan submitted"
                )
                with engine.connect() as db:
                    prior = (
                        db.scalar(
                            text(
                                "SELECT max(id) FROM source_system_sync_run WHERE source_system_id=:source"
                            ),
                            {"source": args.source},
                        )
                        or 0
                    )
                before = ambient()
                try:
                    response = client.post(endpoint + "/sync")
                    assert response.status_code == 202, "Scan submission rejected"
                    run_id = response.json()["id"]
                except httpx.RequestError:
                    # Lost acknowledgements resolve from the one newly queued source job, never a blind second POST.
                    with engine.connect() as db:
                        ids = list(
                            db.scalars(
                                text(
                                    "SELECT id FROM source_system_sync_run WHERE source_system_id=:source AND id>:prior"
                                ),
                                {"source": args.source, "prior": prior},
                            )
                        )
                    assert len(ids) == 1, (
                        "Submission outcome unresolved; stopped without replay"
                    )
                    run_id = ids[0]
                output = args.output / f"run-{run_id}"
                output.mkdir()
                print(
                    json.dumps(
                        {
                            "event": "benchmark_scan_started",
                            "run": run_id,
                            "rate": rate,
                            "repeat": repeat + 1,
                        }
                    ),
                    flush=True,
                )
                (output / "ambient-before.json").write_text(
                    json.dumps(before, indent=2, default=str)
                )
                result = observe(run_id, output)
                after = ambient()
                (output / "ambient-after.json").write_text(
                    json.dumps(after, indent=2, default=str)
                )
                # Wait only for bounded diagnostic delivery, never for correctness work or a second scan.
                sleep(6)
                if args.worker_log:
                    from app.source_systems.benchmark_telemetry import capture_logs

                    capture_logs(
                        args.worker_log,
                        run_id,
                        before["captured_at"],
                        after["captured_at"],
                        output / "worker-telemetry.jsonl",
                    )
                current = snapshot(args.source, output / "exact")
                from app.unity_catalog.sync.generation_coverage import (
                    finalization_pending,
                )

                with SessionLocal() as db:
                    complete_before_retention = not finalization_pending(
                        db, args.source
                    )
                stage = staged_digest(run_id)
                operational_clocks(
                    args.source, output / "operational-after.jsonl.gz", run_id
                )
                clocks = validate_operational_clocks(
                    args.output / "operational-before.jsonl.gz",
                    output / "operational-after.jsonl.gz",
                    str(result["run"]["started_at"]),
                )
                passed = (
                    result["run"]["status"] == "succeeded"
                    and clocks["passed"]
                    and complete_before_retention
                    and current == reference
                    and stage == reference_stage
                    and before["audit"] == after["audit"]
                )
                validity = {
                    "passed": passed,
                    "operational_clocks": clocks,
                    "required_finalization_complete": complete_before_retention,
                    "audit_growth": {
                        k: after["audit"][k] - before["audit"][k]
                        for k in before["audit"]
                    },
                    "semantic_tables": {
                        k: current[k] == reference[k] for k in reference
                    },
                    "staged_provider_fingerprints_equal": stage == reference_stage,
                    "stage": stage,
                    "run_status": result["run"]["status"],
                }
                (output / "validity.json").write_text(json.dumps(validity, indent=2))
                with SessionLocal() as db:
                    report = analyze_run(
                        db,
                        run_id,
                        args.output / "performance",
                        dataset=dataset,
                        scenario="unchanged",
                        validity=output / "validity.json",
                        raw_evidence=str(output),
                    )
                outcome = {
                    "run": run_id,
                    "rate": rate,
                    "repeat": repeat + 1,
                    "passed": passed,
                    "report": str(report),
                    "resources": {
                        k: result[k]
                        for k in ("peak_worker_rss_kib", "peak_pool_rss_kib")
                    },
                }
                outcomes.append(outcome)
                (args.output / "outcomes.json").write_text(
                    json.dumps(outcomes, indent=2)
                )
                assert passed, (
                    "Exact validity mismatch; evidence preserved, stopped before increasing load"
                )
                with engine.connect() as db:
                    statuses = [
                        r[0]
                        for r in db.execute(
                            text(
                                "SELECT summary FROM source_scan_telemetry WHERE run_id=:run"
                            ),
                            {"run": run_id},
                        )
                    ]
                errors = sum(
                    v.get("status_codes", {}).get("429", 0)
                    + v.get("status_codes", {}).get("503", 0)
                    for row in statuses
                    for role in row.get("roles", {}).values()
                    for v in role.get("remote", {}).values()
                )
                assert (
                    after["database"]["deadlocks"] == before["database"]["deadlocks"]
                ), "Database deadlock pressure detected"
                assert (
                    after["database"]["temp_bytes"] - before["database"]["temp_bytes"]
                    < 256 * 1024 * 1024
                ), "Database temporary-file pressure detected"
                assert errors == 0, (
                    "Provider throttling detected; stopped increasing local load"
                )
                assert (
                    result["peak_pool_rss_kib"] is not None
                    and result["peak_pool_rss_kib"] < 2 * 1024 * 1024
                ), "Worker pressure unavailable or above 2-GiB local safety bound"
                retention_started = monotonic()
                archive_staging(run_id, output / "retained-staging")
                with SessionLocal() as db:
                    from app.source_systems.model import SourceSystemSyncRun

                    complete_after_retention = not finalization_pending(db, args.source)
                    receipt = (
                        db.get_one(SourceSystemSyncRun, run_id).scope_json or {}
                    ).get("unity_finalization_receipt")
                    retained_audit = {
                        "records": db.scalar(text("SELECT count(*) FROM audit_record")),
                        "subjects": db.scalar(
                            text("SELECT count(*) FROM audit_record_subject")
                        ),
                    }
                retained = {
                    "passed": complete_before_retention
                    and complete_after_retention
                    and retained_audit == before["audit"],
                    "audit_growth": {
                        key: retained_audit[key] - before["audit"][key]
                        for key in retained_audit
                    },
                    "seconds": monotonic() - retention_started,
                    "required_complete_before": complete_before_retention,
                    "required_complete_after": complete_after_retention,
                    "parent_completion_receipt": receipt,
                }
                (output / "retention-validity.json").write_text(
                    json.dumps(retained, indent=2)
                )
                # Retention is part of benchmark validity, while its duration remains outside individual scan elapsed time.
                validity["retention"] = retained
                validity["passed"] = bool(passed and retained["passed"])
                (output / "validity.json").write_text(json.dumps(validity, indent=2))
                outcomes[-1]["passed"] = validity["passed"]
                (args.output / "outcomes.json").write_text(
                    json.dumps(outcomes, indent=2)
                )
                report_data = json.loads(report.read_text())
                report_data["retention"] = retained
                report_data["validity"]["status"] = (
                    "passed" if validity["passed"] else "failed"
                )
                report.write_text(json.dumps(report_data, indent=2, default=str))
                with report.with_suffix(".md").open("a") as stream:
                    stream.write(
                        "\nPost-scan retention/publication validity (outside scan duration):\n\n```json\n"
                        + json.dumps(retained, indent=2)
                        + "\n```\n"
                    )
                assert retained["passed"], (
                    "Retention lost completion evidence or grew audit; no further scan submitted"
                )
                print(
                    json.dumps(
                        {
                            "event": "benchmark_scan_verified",
                            "run": run_id,
                            "rate": rate,
                            "repeat": repeat + 1,
                        }
                    ),
                    flush=True,
                )
    finally:
        # Restore the original local source limit; production/operator defaults are never modified.
        response = client.patch(
            endpoint + "/connection", json={"connection_options_json": original}
        )
        (args.output / "restoration.json").write_text(
            json.dumps(
                {"original_source_options_restored": response.status_code == 200}
            )
        )
        suite_report(args.output / "performance", suite_started, time())
        client.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # HTTP/library exceptions may contain cookie headers or response payloads; only the fixed class is printed.
        print(
            json.dumps(
                {"event": "benchmark_stopped", "error_type": type(error).__name__}
            ),
            flush=True,
        )
        raise SystemExit(1) from None
