"""Automatic, honest comparisons of existing scan evidence; never launches or tunes a scan."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_performance import digest, read_performance


def mapping(value: object) -> dict:
    # Historical optional/null objects are unavailable evidence, not malformed numeric zeroes.
    return value if isinstance(value, dict) else {}


def read_json(path: Path) -> dict:
    # Missing or older artifacts cannot crash reporting or invent a successful comparison.
    try:
        return mapping(json.loads(path.read_text()))
    except (OSError, ValueError):
        return {}


def report_time(report: dict) -> datetime | None:
    # Historical comparisons must never select a future run when evidence is regenerated later.
    value = report.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return (
            parsed.replace(tzinfo=UTC)
            if parsed.tzinfo is None
            else parsed.astimezone(UTC)
        )
    except ValueError:
        return None


def comparable(left: dict, right: dict) -> list[str]:
    # Workload identities and every recorded effective configuration dimension must agree.
    keys = (
        "dataset",
        "scenario",
        "scope_digest",
        "policy_digest",
        "lineage_digest",
        "configuration",
    )
    a, b = mapping(left.get("manifest")), mapping(right.get("manifest"))
    reasons = []
    for key in keys:
        if a.get(key) is None or b.get(key) is None:
            reasons.append(key + " unavailable")
        elif a[key] != b[key]:
            if (
                key == "configuration"
                and isinstance(a[key], dict)
                and isinstance(b[key], dict)
            ):
                reasons.extend(
                    "configuration." + field + " differs"
                    for field in sorted(a[key].keys() | b[key].keys())
                    if a[key].get(field) != b[key].get(field)
                )
            else:
                reasons.append(key + " differs")
    return reasons


def bottlenecks(performance: dict) -> list[dict]:
    # Rankings use independent evidence and explicitly inclusive worker costs, never fabricated wall-time shares.
    findings = []
    quota, http = performance.get("quota_seconds"), performance.get("http_seconds")
    if quota is not None and http is not None and quota > http:
        findings.append(
            {
                "finding": "Pre-request coordination/wait exceeds HTTP duration",
                "confidence": "high for measured worker cost; not a wall-time decomposition",
                "evidence": {"inclusive_wait_seconds": quota, "http_seconds": http},
            }
        )
    sql = performance.get("sql_seconds")
    if sql is not None and http is not None and sql > http:
        findings.append(
            {
                "finding": "Driver database work exceeds actual HTTP duration",
                "confidence": "high for measured summed cost; does not isolate lock/pool waits or wall-time share",
                "evidence": {
                    "sql_seconds": sql,
                    "http_seconds": http,
                    "sql_executions": performance.get("sql_executions"),
                    "commits": performance.get("commits"),
                },
            }
        )
    for phase in sorted(
        performance.get("phases", []), key=lambda p: p["seconds"], reverse=True
    )[:3]:
        findings.append(
            {
                "finding": "Large inclusive worker phase: " + phase["name"],
                "confidence": "measured cost; timers overlap",
                "evidence": phase,
            }
        )
    return findings


def discovery_quanta(report: dict) -> dict:
    # Prefer complete captured execution logs; periodic summaries remain an explicitly partial fallback.
    from app.source_systems.telemetry_store import combine

    roles = mapping(mapping(report.get("log_operations")).get("run_roles"))
    merged: dict[str, object] = {}
    if roles:
        for role in roles.values():
            combine(merged, mapping(role).get("coordination"))
    else:
        for row in report.get("raw_metrics", []):
            for role in mapping(mapping(row).get("roles")).values():
                combine(merged, mapping(role).get("coordination"))
    claims, pages = merged.get("catalog_claims"), merged.get("quantum_pages")
    return {
        "availability": "captured execution logs"
        if roles
        else "partial periodic delivery",
        "claims": claims,
        "preparations": merged.get("catalog_preparations"),
        "pages": pages,
        "pages_per_claim": pages / claims
        if isinstance(pages, (int, float))
        and isinstance(claims, (int, float))
        and claims
        else None,
        "seconds": merged.get("quantum_seconds"),
        "maximum_seconds": merged.get("max_quantum_seconds"),
        "normalized_payload_bytes": merged.get("quantum_payload_bytes"),
        "yield_reasons": {
            k.removeprefix("quantum_yield_"): v
            for k, v in merged.items()
            if k.startswith("quantum_yield_")
        },
        "page_count_distribution": {
            k.removeprefix("quantum_page_count_"): v
            for k, v in merged.items()
            if k.startswith("quantum_page_count_")
        },
        "maximum_scheduling_wait_upper_bound_seconds": merged.get(
            "max_scheduling_wait_upper_bound_seconds"
        ),
        "cancellation_detection_to_cleanup_seconds": merged.get(
            "quantum_cancel_cleanup_seconds"
        ),
    }


def application_batches(report: dict) -> dict:
    # Old reports have no committed-batch evidence; reuse captured roles or the same periodic numeric summaries.
    from app.source_systems.telemetry_store import combine

    roles = mapping(mapping(report.get("log_operations")).get("run_roles"))
    result: dict[str, object] = {}
    if roles:
        for role in roles.values():
            combine(result, mapping(role).get("application_batches"))
    else:
        for row in report.get("raw_metrics", []):
            for role in mapping(mapping(row).get("roles")).values():
                combine(result, mapping(role).get("application_batches"))
    return {
        "availability": "captured committed transactions"
        if roles and result
        else "partial periodic delivery"
        if result
        else "unavailable",
        "kinds": result,
        "duration_contract": "database begin to successful commit; includes fences/flush, excludes replay serialization and pool acquisition",
        "histogram_contract": "fixed noncumulative upper-bound buckets; percentile bucket is an upper bound",
    }


def analyze_run(
    db: Session,
    run_id: int,
    directory: Path,
    *,
    dataset: str | None = None,
    scenario: str | None = None,
    validity: Path | None = None,
    raw_evidence: str | None = None,
) -> Path:
    # This trusted local harness reads existing results; ordinary application scans only retain their telemetry/UI.
    directory = directory.resolve()
    validity = validity.resolve() if validity else None
    raw_evidence = str(Path(raw_evidence).resolve()) if raw_evidence else None
    run = db.get_one(SourceSystemSyncRun, run_id)
    settings = run.performance_settings or {}
    performance = read_performance(db, run).model_dump(mode="json")
    configuration = {
        k: v
        for k, v in settings.items()
        if k
        not in {
            "source_id",
            "commit_revision",
            "code_digest",
            "policy_id",
            "policy_digest",
            "scope_digest",
            "lineage_digest",
        }
    }
    report = {
        "report_version": 2,
        "run_id": run_id,
        "source_id": run.source_system_id,
        "status": run.status,
        "created_at": run.created_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "commit_revision": settings.get("commit_revision"),
        "manifest": {
            "dataset": dataset,
            "scenario": scenario,
            "scope_digest": settings.get("scope_digest"),
            "policy_digest": settings.get("policy_digest"),
            "lineage_digest": settings.get("lineage_digest"),
            "configuration": configuration or None,
        },
        "performance": performance,
        "counts": {
            "observed": run.assets_discovered,
            "created": run.assets_created,
            "changed": run.assets_updated,
            "unchanged": run.assets_unchanged,
            "missing": run.assets_marked_missing,
        },
        "throughput_assets_per_second": run.assets_discovered
        / performance["elapsed_seconds"]
        if performance.get("elapsed_seconds")
        else None,
        "validity": {
            "evidence": str(validity) if validity else None,
            "status": "not supplied",
        },
        "raw_evidence": raw_evidence,
        "gaps": [
            "Periodic diagnostic persistence is best effort; hard process loss may omit the last five seconds or a failed delivery interval.",
            "Summed workers/phases overlap; do not sum into wall time.",
            "Scheduling delay is an upper bound for pure capacity waiting; includes polling and dispatch.",
            "Pure pool/lock waiting is unavailable; acquisition and ownership phase timers include database work.",
            "Telemetry writer SQL/commits belong to the separate telemetry role; background/observer logs are separate.",
            "No statistical confidence follows from a single scan.",
            "In-flight HTTP/phase spans are incomplete until they close; hard crashes can omit an unfinished span in addition to the last delivery interval.",
            "Process CPU timers overlap concurrent heartbeat/writer threads; use sampled process resources rather than summing role CPU times.",
        ],
        "instrumentation_overhead": {
            "delivery_cadence_seconds": 5,
            "per_asset_writes": 0,
            "writer_cost": "separate telemetry-role logs; unavailable unless captured",
        },
    }
    if validity is not None and validity.exists():
        evidence = json.loads(validity.read_text())
        report["validity"]["status"] = (
            "passed" if evidence.get("passed") is True else "failed or incomplete"
        )
    from app.source_systems.telemetry_model import ScanTelemetryRecord

    report["raw_metrics"] = list(
        db.scalars(
            select(ScanTelemetryRecord.summary).where(
                ScanTelemetryRecord.run_id == run_id
            )
        )
    )
    report["code_digest"] = settings.get("code_digest")
    contracts = {}
    for row in report["raw_metrics"]:
        values = row.get("execution_contracts")
        if isinstance(values, list):
            for contract in values:
                if isinstance(contract, dict):
                    contracts[digest(contract)] = contract
    configuration["observed_execution_contracts"] = (
        [contracts[key] for key in sorted(contracts)] if contracts else None
    )

    context = Path(raw_evidence) if raw_evidence else None
    if context is not None and context.is_dir():
        before, after = (
            read_json(context / "ambient-before.json"),
            read_json(context / "ambient-after.json"),
        )
        report["ambient"] = {"before": before, "after": after}
        report["log_operations"] = read_json(context / "worker-telemetry.json")
        report["resources"] = {
            key: value
            for key, value in read_json(context / "result.json").items()
            if key != "run"
        }
        configuration["database_context"] = {
            "settings": before.get("settings"),
            "identity": before.get("identity"),
        }
        report["manifest"]["configuration"] = configuration
    directory.mkdir(parents=True, exist_ok=True)
    report["historical_baselines"] = []
    baseline_paths = set((directory.parent / "baselines").glob("*.json"))
    for path in sorted(baseline_paths):
        value = read_json(path)
        observations = {}
        for name, row in value.items():
            if isinstance(row, dict) and "combined" in row and "run" in row:
                observations[name] = {
                    "execution_seconds": row["run"].get("elapsed_seconds"),
                    "scanner_and_heartbeat_sql": mapping(
                        row["combined"].get("database")
                    ).get("queries"),
                    "scanner_and_heartbeat_commits": mapping(
                        row["combined"].get("database")
                    ).get("commits"),
                }
        report["historical_baselines"].append(
            {
                "artifact": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "measurements": observations or value.get("performance"),
                "directly_comparable": bool(value.get("manifest"))
                and not comparable(report, value)
                and value.get("status") == "succeeded"
                and mapping(value.get("validity")).get("status") == "passed",
                "reason": "Modern manifests are evaluated by the same comparison rules; legacy dimensions/role boundaries remain unavailable.",
            }
        )
    # Existing sibling campaign artifacts supply history without a new registry or additional scans.
    paths = set(directory.glob("run-*.json")) | set(
        directory.parent.parent.glob("*/performance/run-*.json")
    )
    recent = sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)[:2000]
    report["history_search"] = {
        "available_artifacts": len(paths),
        "automatic_limit": 2000,
        "explicit_baselines_always_included": True,
    }
    older = []
    for path in set(recent) | baseline_paths:
        candidate = read_json(path)
        timestamp, current = report_time(candidate), report_time(report)
        if (
            candidate.get("run_id") != run_id
            and timestamp is not None
            and current is not None
            and timestamp < current
        ):
            older.append((path, candidate))
    older.sort(
        key=lambda item: (
            str(item[1].get("created_at") or ""),
            item[1].get("run_id") if isinstance(item[1].get("run_id"), int) else 0,
            str(item[0]),
        )
    )
    matches = [
        (p, c)
        for p, c in older
        if not comparable(report, c)
        and c.get("status") == "succeeded"
        and mapping(c.get("validity")).get("status") == "passed"
    ]
    report["comparisons"] = {}
    for label, item in [
        ("original_comparable_baseline", matches[0] if matches else None),
        ("latest_comparable", matches[-1] if matches else None),
    ]:
        if item is None:
            report["comparisons"][label] = {
                "available": False,
                "reason": "No prior successful exact-validity report with all matching dimensions",
            }
        else:
            path, prior = item
            report["comparisons"][label] = {
                "available": True,
                "report": str(path),
                "elapsed_seconds": mapping(prior.get("performance")).get(
                    "elapsed_seconds"
                ),
                "sql_executions": mapping(prior.get("performance")).get(
                    "sql_executions"
                ),
                "commits": mapping(prior.get("performance")).get("commits"),
                "performance": prior.get("performance"),
                "throughput_assets_per_second": prior.get(
                    "throughput_assets_per_second"
                ),
                "resources": prior.get("resources"),
                "counts": prior.get("counts"),
            }
    report["incomparable"] = [
        {"report": str(p), "reasons": comparable(report, c)}
        for p, c in older
        if comparable(report, c)
    ]
    report["excluded_history"] = [
        {
            "report": str(path),
            "status": candidate.get("status"),
            "validity": candidate.get("validity"),
        }
        for path, candidate in older
        if candidate.get("status") != "succeeded"
        or mapping(candidate.get("validity")).get("status") != "passed"
    ]
    report["discovery_quanta"] = discovery_quanta(report)
    report["application_batches"] = application_batches(report)
    report["bottlenecks"] = bottlenecks(performance)
    report["comparison_key"] = digest(report["manifest"])
    output = directory / f"run-{run_id}.json"
    output.write_text(json.dumps(report, indent=2, default=str))
    lines = [
        f"# Scan {run_id}: {run.status}",
        "",
        f"Scenario: {scenario or 'unavailable'}; dataset: {dataset or 'unavailable'}.",
        f"Exact validity: {report['validity']['status']}. "
        + (f"[Evidence]({validity})." if validity else "Evidence unavailable."),
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    for key in (
        "elapsed_seconds",
        "execution_seconds",
        "queue_seconds",
        "worker_seconds",
        "scheduling_wait_upper_bound_seconds",
        "quota_seconds",
        "cooldown_seconds",
        "quota_database_seconds",
        "http_seconds",
        "requests",
        "retries",
        "response_bytes",
        "sql_executions",
        "sql_seconds",
        "commits",
        "commit_seconds",
    ):
        lines.append(
            f"| {key} | {performance.get(key) if performance.get(key) is not None else 'unavailable'} |"
        )
    lines += [
        "",
        "Phase durations are summed inclusive worker durations and overlap SQL, quota and HTTP. No additive percentage chart is valid.",
        "",
        "Inclusive processing phases:",
        "| Phase | Worker seconds | SQL executions |",
        "|---|---:|---:|",
        *[
            f"| {row['name']} | {row['seconds']} | {row.get('queries', 'unavailable')} |"
            for row in performance.get("phases", [])
        ],
        "",
        "Throughput, resources and configuration:",
        "```json",
        json.dumps(
            {
                "throughput_assets_per_second": report["throughput_assets_per_second"],
                "resources": report.get("resources"),
                "configuration": report["manifest"]["configuration"],
                "instrumentation_overhead": report["instrumentation_overhead"],
            },
            indent=2,
        ),
        "```",
        "",
        "Discovery quanta (setup once per claim, pages independently committed):",
        "```json",
        json.dumps(report["discovery_quanta"], indent=2),
        "```",
        "",
        "Committed application transactions:",
        "```json",
        json.dumps(report["application_batches"], indent=2),
        "```",
        "",
        "Comparisons:",
        "```json",
        json.dumps(report["comparisons"], indent=2),
        "```",
        "",
        "Incomparable history:",
        "```json",
        json.dumps(report["incomparable"], indent=2),
        "```",
        "",
        "Evidence-based bottlenecks:",
        *[
            "- " + row["finding"] + " (" + row["confidence"] + ")"
            for row in report["bottlenecks"]
        ],
        "",
        "Gaps:",
        *["- " + gap for gap in report["gaps"]],
        "",
        f"[Raw evidence]({raw_evidence})."
        if raw_evidence
        else "Raw evidence unavailable.",
    ]
    output.with_suffix(".md").write_text("\n".join(lines) + "\n")
    return output


def suite_report(directory: Path, started: float, completed: float) -> None:
    # Total suite time includes observers, validation and retention; individual scan elapsed times remain separate.
    reports = [read_json(p) for p in directory.glob("run-*.json")]
    groups: dict[str, list[float]] = {}
    for report in reports:
        if (
            report.get("status") == "succeeded"
            and mapping(report.get("validity")).get("status") == "passed"
        ):
            rate = str(
                mapping(mapping(report.get("performance")).get("settings")).get(
                    "request_rate", "unavailable"
                )
            )
            elapsed = mapping(report.get("performance")).get("elapsed_seconds")
            if elapsed is not None:
                groups.setdefault(rate, []).append(elapsed)
    # Summaries retain every independent metric; overlapping worker durations are never added into wall time.
    distributions = {}
    for rate in groups:
        rows = [
            r
            for r in reports
            if r.get("status") == "succeeded"
            and mapping(r.get("validity")).get("status") == "passed"
            and str(
                mapping(mapping(r.get("performance")).get("settings")).get(
                    "request_rate", "unavailable"
                )
            )
            == rate
        ]
        metrics = {}
        for key in (
            "elapsed_seconds",
            "quota_seconds",
            "cooldown_seconds",
            "quota_database_seconds",
            "http_seconds",
            "requests",
            "retries",
            "sql_executions",
            "sql_seconds",
            "commits",
            "commit_seconds",
        ):
            values = [
                v
                for r in rows
                if isinstance(
                    (v := mapping(r.get("performance")).get(key)), (int, float)
                )
            ]
            metrics[key] = (
                {
                    "available_samples": len(values),
                    "minimum": min(values),
                    "maximum": max(values),
                    "median": median(values),
                }
                if values
                else None
            )
        distributions[rate] = metrics
    result = {
        "metric_distributions_by_rate": distributions,
        "suite_elapsed_seconds": completed - started,
        "individual_runs": [
            {
                "run_id": r.get("run_id"),
                "elapsed_seconds": mapping(r.get("performance")).get("elapsed_seconds"),
            }
            for r in reports
        ],
        "controlled_rate_groups": {
            rate: {
                "repetitions": len(values),
                "minimum": min(values),
                "maximum": max(values),
                "median": median(values),
            }
            for rate, values in groups.items()
        },
        "notes": [
            "Cross-rate comparisons intentionally change one configuration dimension; they are controlled experiments, not identical-configuration regressions.",
            "Inspect exact validity, resources, background/cache conditions and per-run manifests before recommending a local rate.",
        ],
    }
    (directory / "suite.json").write_text(json.dumps(result, indent=2))
