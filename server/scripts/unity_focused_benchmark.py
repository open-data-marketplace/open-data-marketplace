"""One unchanged public scan of the secured final fixture, never a stress-suite launcher."""

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx2 as httpx
from sqlalchemy import text

from app.connectors.models import DiscoveryScope
from app.core.database.session import SessionLocal, engine
from app.source_systems.benchmark_reporting import analyze_run
from app.source_systems.benchmark_telemetry import capture_logs
from app.source_systems.scan_performance import digest
from app.unity_catalog.sync.generation_coverage import finalization_pending
from scripts.benchmark_unity import validate_operational_clocks
from scripts.scan_harness import begin_attempt, finish_attempt, write_once
from scripts.unity_assurance import (
    SPECS,
    capture_table,
    claims_digest,
    operational_file,
    pinned_snapshot,
    withheld_digest,
)
from scripts.unity_baseline_backup import checksum
from scripts.unity_provider_manifest import verify as verify_provider


def configurations() -> dict:
    # Shared mapping/grant/domain writers are covered directly, without inventing a revision cache.
    tables = (
        "source_system",
        "source_system_connection",
        "source_scan_policy",
        "source_scan_scope_rule",
        "source_scan_domain_rule",
        "source_filter_group",
        "source_scope_grant",
        "source_domain_grant",
        "source_filter_group_policy",
        "domain",
        "application_domain",
    )
    result = {}
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        for table in tables:
            digest, cursor, count = hashlib.sha256(), 0, 0
            while True:
                projection = (
                    "(to_jsonb(t)-'execution_generation'-'updated_at')::text"
                    if table == "source_system"
                    else "to_jsonb(t)::text"
                )
                rows = db.execute(
                    text(
                        f"SELECT id,{projection} FROM {table} t WHERE id>:cursor ORDER BY id LIMIT 500"
                    ),
                    {"cursor": cursor},
                ).all()
                if not rows:
                    break
                for _, value in rows:
                    digest.update((value + "\n").encode())
                    count += 1
                cursor = rows[-1][0]
            result[table] = {"rows": count, "sha256": digest.hexdigest()}
    return result


def require_idle() -> None:
    # Shared services cannot acquire another benchmark while any public scan is active.
    with engine.connect() as db:
        active = db.scalar(
            text(
                "SELECT id FROM source_system_sync_run WHERE status IN ('queued','running') LIMIT 1"
            )
        )
        identity = db.scalar(
            text(
                "SELECT current_database()='marketplace_test' AND host(inet_server_addr())='127.0.0.1'"
            )
        )
    if active is not None or identity is not True:
        raise ValueError("Local database identity or idle-queue gate failed")


def snapshot(output: Path, *, run: int = -1, epoch: int = -1) -> dict:
    # Keep immutable input pinned across per-stream retries, never across provider/HTTP/quota work.
    result = {}
    with pinned_snapshot(engine) as pinned:
        for source in (13, 14):
            target = output / f"source{source}"
            streams = {}
            for name in SPECS:
                if (source == 13 or run < 0) and name in {"claims", "withheld"}:
                    continue
                for attempt in range(3):
                    try:
                        streams[name] = capture_table(
                            engine,
                            target,
                            name,
                            pinned,
                            source=source,
                            run=run if source == 14 else -1,
                            epoch=epoch,
                        )
                        break
                    except Exception:
                        if attempt == 2:
                            raise
            operational_file(target, target / "operational.jsonl.gz")
            result[str(source)] = streams
    write_once(output / "manifest.json", result)
    return result


def verify_reference(current: dict, baseline: dict) -> None:
    # Exact reference hashes include identity, attributes, edges, assignments, lifecycle and semantic clocks.
    for source in ("13", "14"):
        reference = baseline["source_manifests"][source]
        if any(
            current[source][name] != reference[name]
            for name in reference
            if not name.startswith("operational_")
            and name not in {"claims", "withheld"}
        ):
            raise ValueError(
                "Current state differs from accepted reference; no expected values changed"
            )


def check_baseline(value: dict) -> None:
    # A prepared but unrestored archive is not permission to risk the protected acceptance baseline.
    if not all(
        value.get(key) is True
        for key in ("database_verified", "provider_verified", "artifact_verified")
    ):
        raise ValueError("Baseline verification is incomplete")
    backup = value["backup"]
    if backup.get("full_restore_verified") is not True:
        raise ValueError("Full backup restoration has not been verified")
    if checksum(Path(backup["archive"])) != backup["sha256"]:
        raise ValueError("Baseline archive checksum changed")
    artifact = json.loads(Path(value["frozen_build"]).read_text())
    root = Path(artifact["runtime"])
    if any(
        checksum(root / name) != digest for name, digest in artifact["files"].items()
    ):
        raise ValueError("Frozen runtime changed")
    commands = subprocess.check_output(
        ["ps", "-axo", "command"], text=True
    ).splitlines()
    prefix = str(root / "server/.venv/bin/python")
    workers = [
        command
        for command in commands
        if command.startswith(prefix) and command.endswith("-m scripts.sync_worker")
    ]
    api = [
        command
        for command in commands
        if command.startswith(prefix) and "-m uvicorn app.main:app" in command
    ]
    if len(workers) != 3 or len(api) != 1 or "--reload" in api[0]:
        raise ValueError("Frozen API/three-worker process contract changed")
    if configurations() != value["configuration"]:
        raise ValueError(
            "Mapping, grants, source defaults or domain configuration changed"
        )


def scope_for_run(run: int) -> dict:
    # Read only the completed job's request and effective selection, never its large progress/enumeration payload.
    with engine.connect() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='5s'"))
        row = (
            db.execute(
                text(
                    "SELECT source_system_id,status,scope_json->'requested' requested,scope_json->'effective' effective,performance_settings->>'scope_digest' raw_digest FROM source_system_sync_run WHERE id=:run"
                ),
                {"run": run},
            )
            .mappings()
            .one_or_none()
        )
    if row is None or row["source_system_id"] != 14 or row["status"] != "succeeded":
        raise ValueError("Scope reference requires a successful Source14 job")
    requested, effective = row["requested"], row["effective"]
    if (
        not isinstance(requested, dict)
        or not isinstance(effective, dict)
        or not row["raw_digest"]
    ):
        raise ValueError("Complete scope evidence is unavailable")
    if set(requested) - DiscoveryScope.model_fields.keys():
        raise ValueError("Unknown requested scope fields cannot prove equivalence")
    return {
        "run": run,
        "requested": DiscoveryScope.model_validate(requested).model_dump(mode="json"),
        "effective": effective,
        "raw_digest": row["raw_digest"],
    }


def baseline_scope(baseline: dict) -> dict:
    # Select the retained successful reference by pinned settings, then freeze its exact selection before submission.
    expected = baseline["effective_settings"]
    candidates = []
    for path in baseline["performance_references"]:
        report = json.loads(Path(path).read_text())
        settings = report.get("performance", {}).get("settings", {})
        if (
            report.get("source_id") == 14
            and report.get("status") == "succeeded"
            and all(
                settings.get(key) == expected.get(key)
                for key in (
                    "code_digest",
                    "scope_digest",
                    "policy_digest",
                    "lineage_digest",
                    "scan_flags",
                )
            )
        ):
            candidates.append(int(report["run_id"]))
    if not candidates:
        raise ValueError("No matching retained scope reference is available")
    reference = scope_for_run(max(candidates))
    if reference["raw_digest"] != expected["scope_digest"]:
        raise ValueError("Retained scope reference changed")
    return reference


def compare_scopes(reference: dict, current: dict) -> dict:
    # Defaults may have different telemetry encodings; actual requested/effective membership must still agree exactly.
    if (
        reference["requested"] != current["requested"]
        or reference["effective"] != current["effective"]
    ):
        raise ValueError("Requested or effective scan scope changed")
    return {
        "passed": True,
        "reference_run": reference["run"],
        "run": current["run"],
        "reference_raw_digest": reference["raw_digest"],
        "current_raw_digest": current["raw_digest"],
        "raw_digests_equal": reference["raw_digest"] == current["raw_digest"],
        "normalized_request_digest": digest(current["requested"]),
        "effective_scope_digest": digest(current["effective"]),
        "contract": "Full normalized request and effective scope equality; raw telemetry remains unchanged and reporting comparability is not overridden",
    }


def submit_once(client: httpx.Client, output: Path) -> int:
    # An ambiguous acknowledgement retains intent and never causes an automatic second public scan.
    write_once(
        output / "submission-intent.json",
        {"source": 14, "at": datetime.now(UTC).isoformat(), "retry_post": False},
    )
    response = client.post("/source-systems/14/sync", json={})
    if response.status_code != 202:
        raise ValueError("Public scan submission rejected; no retry submitted")
    run = int(response.json()["id"])
    write_once(output / "submission.json", {"source": 14, "run": run})
    return run


def run_once(baseline: dict, output: Path, storage_state: Path) -> None:
    # One submission is allowed; uncertain acknowledgement stops rather than risking duplicate scans.
    check_baseline(baseline)
    output.mkdir(parents=True, exist_ok=False)
    require_idle()
    reference_scope = baseline_scope(baseline)
    provider = verify_provider(
        Path(baseline["original_evidence"]), output / "provider-before"
    )
    if provider["passed"] is not True:
        raise ValueError("Provider fixture differs from the secured baseline")
    if configurations() != baseline["configuration"]:
        raise ValueError("Configuration changed during fixture verification")
    before = snapshot(output / "before")
    verify_reference(before, baseline)
    with engine.connect() as db:
        audit_before = db.scalar(text("SELECT coalesce(max(id),0) FROM audit_record"))
    state = json.loads(storage_state.read_text())
    cookies = httpx.Cookies()
    for cookie in state.get("cookies", []):
        cookies.set(
            cookie["name"],
            cookie["value"],
            domain=cookie.get("domain", "127.0.0.1"),
            path=cookie.get("path", "/"),
        )
    with httpx.Client(
        base_url="http://127.0.0.1:8080/api",
        cookies=cookies,
        timeout=30,
        headers={"X-Marketplace-CSRF": "1"},
    ) as client:
        require_idle()
        run = submit_once(client, output)
        started = time.monotonic()
        with (output / "progress.jsonl").open("x") as progress:
            while time.monotonic() - started < 6 * 3600:
                response = client.get(f"/source-systems/14/sync-runs/{run}/progress")
                if response.status_code != 200:
                    raise ValueError(
                        "Authorized progress read failed; public run preserved"
                    )
                value = response.json()
                progress.write(
                    json.dumps(
                        {
                            key: value.get(key)
                            for key in (
                                "run_id",
                                "status",
                                "assets_discovered",
                                "assets_created",
                                "assets_updated",
                                "assets_marked_missing",
                            )
                        }
                    )
                    + "\n"
                )
                progress.flush()
                if value["status"] not in {"queued", "running"}:
                    if value["status"] != "succeeded":
                        raise ValueError(
                            "Scan did not succeed; failed evidence preserved"
                        )
                    break
                time.sleep(5)
            else:
                raise ValueError(
                    "Harness deadline reached; scan left intact, not resubmitted"
                )
    with engine.connect() as db:
        row = dict(
            db.execute(
                text(
                    "SELECT r.id,r.source_system_id,r.status,r.started_at,r.completed_at,r.performance_settings,r.assets_created,r.assets_updated,r.assets_marked_missing,d.epoch,d.phase,d.comparison,d.finalization FROM source_system_sync_run r JOIN source_staged_discovery d ON d.run_id=r.id WHERE r.id=:run"
                ),
                {"run": run},
            )
            .mappings()
            .one()
        )
        audit_after = db.scalar(text("SELECT coalesce(max(id),0) FROM audit_record"))
    if row["source_system_id"] != 14 or any(
        row[key]
        for key in ("assets_created", "assets_updated", "assets_marked_missing")
    ):
        raise ValueError("Not an unchanged Source14 result")
    settings = row["performance_settings"]
    for key in (
        "code_digest",
        "policy_digest",
        "lineage_digest",
        "request_rate",
        "worker_processes",
        "quantum_pages",
        "quantum_seconds",
        "quantum_bytes",
        "application_batch_size",
        "application_batch_bytes",
        "comparison_batch_size",
        "finalization_batch_size",
        "comparison_mode",
        "application_mode",
        "scan_flags",
    ):
        if settings.get(key) != baseline["effective_settings"].get(key):
            raise ValueError(
                "Run configuration is incomparable with the secured baseline"
            )
    write_once(
        output / "scope-equivalence.json",
        compare_scopes(reference_scope, scope_for_run(run)),
    )
    if configurations() != baseline["configuration"]:
        raise ValueError("Configuration changed during the measurement")
    after = snapshot(output / "after", run=run, epoch=row["epoch"])
    verify_reference(after, baseline)
    verify_provider(Path(baseline["original_evidence"]), output / "provider-after")
    clocks = validate_operational_clocks(
        output / "before/source14/operational.jsonl.gz",
        output / "after/source14/operational.jsonl.gz",
        str(row["started_at"]),
    )
    source13_clocks = all(
        before["13"][name] == after["13"][name] for name in before["13"]
    )
    claims = claims_digest(output / "after/source14")
    withheld = withheld_digest(output / "after/source14")
    with SessionLocal() as db:
        ready = not finalization_pending(db, 14)
    proofs = row["comparison"]
    passed = (
        clocks["passed"]
        and source13_clocks
        and claims == baseline["claims"]
        and withheld == baseline["withheld"]
        and ready
        and audit_before == audit_after
        and row["phase"] == "finished"
        and row["finalization"].get("required_complete") is True
        and all(
            proofs.get(kind + "_verification", {}).get("done") is True
            for kind in ("applied", "missing")
        )
    )
    validity = {
        "passed": passed,
        "run": run,
        "operational_clocks": clocks,
        "source13_exact": source13_clocks,
        "claims": claims,
        "withheld": withheld,
        "readiness": ready,
        "audit_max_id_unchanged": audit_before == audit_after,
        "trace": {
            "available": False,
            "reason": "API-only focused workflow; no browser trace generated",
        },
    }
    write_once(output / "validity.json", validity)
    # Existing report generation retains overlap/attribution caveats and compares the same final dataset.
    telemetry = output / "worker-telemetry.jsonl"
    capture_logs(
        [Path(path) for path in baseline["worker_logs"]],
        run,
        row["started_at"].replace(tzinfo=UTC).isoformat(),
        row["completed_at"].replace(tzinfo=UTC).isoformat(),
        telemetry,
    )
    reports = output / "performance"
    reports.mkdir()
    for reference in baseline["performance_references"]:
        shutil.copy2(reference, reports / Path(reference).name)
    with SessionLocal() as db:
        analyze_run(
            db,
            run,
            reports,
            dataset=baseline["dataset"],
            scenario="unchanged",
            validity=output / "validity.json",
            raw_evidence=str(output),
        )
    if not passed:
        raise ValueError(
            "Exact validation failed; reports and failed evidence retained"
        )


def main() -> None:
    # Planning is the default: this task can validate the command without launching a new scan.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--storage-state", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_text())
    if not args.execute:
        print(
            json.dumps(
                {
                    "mode": "plan",
                    "new_scans": 0,
                    "source": 14,
                    "baseline": str(args.baseline),
                    "full_restore_verified": baseline.get("backup", {}).get(
                        "full_restore_verified", False
                    ),
                }
            )
        )
        return
    if args.storage_state is None:
        parser.error("Execution requires an existing authenticated storage-state file")
    identifier = begin_attempt(args.output / "attempts", "one unchanged public scan")
    target = args.output / "attempts" / identifier / "evidence"
    try:
        run_once(baseline, target, args.storage_state)
    except Exception as error:
        write_once(
            args.output / "attempts" / identifier / "failure.json",
            {
                "type": type(error).__name__,
                "sensitive_details_omitted": True,
                "public_run_never_reset_or_resubmitted": True,
            },
        )
        finish_attempt(args.output / "attempts", identifier, 1)
        raise SystemExit(
            "Focused verification failed; inspect retained private evidence"
        ) from None
    finish_attempt(args.output / "attempts", identifier, 0)


if __name__ == "__main__":
    main()
