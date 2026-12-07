"""Attribute existing structured scan logs without retaining arbitrary application log text."""

import json
from datetime import datetime
from pathlib import Path

from app.source_systems.telemetry_store import combine


def _event_payload(line: str, event: str) -> dict | None:
    # The same evidence reader accepts JSON stdout and legacy/local worker receipts.
    try:
        if line.lstrip().startswith("{"):
            record = json.loads(line)
            payload = (
                record.get(event)
                if isinstance(record, dict) and record.get("event") == event
                else None
            )
        else:
            _, marker, body = line.partition(f"event={event} ")
            payload = json.loads(body) if marker else None
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def capture_logs(
    paths: list[Path], run_id: int, start: str, end: str, output: Path
) -> dict:
    # Only fixed telemetry numeric aggregates cross this boundary; SQL text, parameters and other log lines are discarded.
    run_roles: dict[str, object] = {}
    background_roles: dict[str, object] = {}
    window_start, window_end = (
        datetime.fromisoformat(start),
        datetime.fromisoformat(end),
    )
    # Event evidence is captured alongside numeric totals, without copying arbitrary application logs.
    from app.source_systems.worker_activity import summarize

    activity = []
    for path in paths:
        if not path.exists():
            continue
        with path.open() as stream:
            for line in stream:
                row = _event_payload(line, "scan_worker_activity")
                if row is None:
                    continue
                try:
                    anchor = datetime.fromisoformat(row["anchor"])
                    if row["run_id"] != run_id and not (
                        row["run_id"] == 0 and window_start <= anchor <= window_end
                    ):
                        continue
                    clean = {
                        key: row[key]
                        for key in (
                            "version",
                            "trace",
                            "run_id",
                            "pid",
                            "role",
                            "anchor",
                            "sequence",
                            "terminal",
                            "intervals",
                        )
                    }
                    for key in (
                        "source_id",
                        "child_id",
                        "attempt",
                        "runnable_wait_upper_seconds",
                    ):
                        clean[key] = row.get(key)
                    if len(clean["intervals"]) <= 128:
                        activity.append(clean)
                except (ValueError, KeyError, TypeError):
                    continue
    output.with_suffix(".activity.json").write_text(
        json.dumps({"summary": summarize(activity), "chunks": activity}, indent=2)
    )
    records = 0
    with output.open("w") as evidence:
        for path in paths:
            if not path.exists():
                continue
            with path.open() as stream:
                for line in stream:
                    row = _event_payload(line, "scan_telemetry")
                    if row is None:
                        continue
                    role = row.get("role", "unattributed_legacy")
                    if role not in {
                        "scanner",
                        "heartbeat",
                        "claim",
                        "queue",
                        "maintenance",
                        "observer",
                        "benchmark_observer",
                        "telemetry",
                        "unattributed_legacy",
                    }:
                        continue
                    target = None
                    if row.get("run_id") == run_id:
                        target = run_roles
                    elif row.get("run_id") == 0 and row.get("captured_at"):
                        try:
                            if (
                                window_start
                                <= datetime.fromisoformat(row["captured_at"])
                                <= window_end
                            ):
                                target = background_roles
                        except (ValueError, TypeError):
                            continue
                    if target is None:
                        continue
                    numeric: dict[str, object] = {}
                    for key in (
                        "worker_seconds",
                        "resources",
                        "database",
                        "coordination",
                        "phases",
                        "remote",
                        "application_batches",
                    ):
                        if isinstance(row.get(key), (int, float)):
                            numeric[key] = row[key]
                        elif isinstance(row.get(key), dict):
                            cleaned: dict[str, object] = {}
                            combine(cleaned, row[key])
                            numeric[key] = cleaned
                    totals = target.setdefault(role, {})
                    assert isinstance(totals, dict)
                    combine(totals, numeric)
                    evidence.write(
                        json.dumps(
                            {
                                "run_id": row.get("run_id"),
                                "role": role,
                                "captured_at": row.get("captured_at"),
                                "metrics": numeric,
                            }
                        )
                        + "\n"
                    )
                    records += 1
    result = {
        "worker_activity": summarize(activity),
        "worker_activity_evidence": str(output.with_suffix(".activity.json")),
        "records": records,
        "run_roles": run_roles,
        "background_window_roles": background_roles,
        "availability": "structured log aggregates; completed-unit window for background; overlapping wall/CPU timers must not be summed"
        if records
        else "unavailable",
    }
    output.with_suffix(".json").write_text(json.dumps(result, indent=2))
    return result
