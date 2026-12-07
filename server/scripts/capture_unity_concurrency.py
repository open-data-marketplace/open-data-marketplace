"""Read-only operational snapshots for the separate Unity concurrency benchmark."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from time import time

from sqlalchemy import text

from app.core.config import database_settings, job_settings, unity_staging_settings
from app.core.database.session import SessionLocal


def main() -> None:
    # No observer queues scans, resets statistics or retains credentials/provider payloads.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with SessionLocal() as db, db.begin():
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='5s'"))
        identity = dict(
            db.execute(
                text(
                    "SELECT current_database() AS database,current_user AS role,inet_server_addr()::text AS address,inet_server_port() AS port,current_setting('server_version') AS version,current_schema() AS schema"
                )
            )
            .mappings()
            .one()
        )
        run = (
            db.execute(
                text(
                    "SELECT id,status,execution_generation,started_at,completed_at,assets_discovered,assets_created,assets_updated,assets_unchanged,assets_marked_missing FROM source_system_sync_run WHERE id=:run"
                ),
                {"run": args.run_id},
            )
            .mappings()
            .one()
        )
        stage = (
            db.execute(
                text(
                    "SELECT epoch,phase,dispatch,bytes_reserved,pages,populations,attempts,replays,comparison,finalization FROM source_staged_discovery WHERE run_id=:run"
                ),
                {"run": args.run_id},
            )
            .mappings()
            .one_or_none()
        )
        children = list(
            db.execute(
                text(
                    "SELECT status,count(*) AS work,sum(attempt) AS attempts FROM source_staged_catalog_work WHERE run_id=:run GROUP BY status"
                ),
                {"run": args.run_id},
            ).mappings()
        )
        activity = list(
            db.execute(
                text(
                    "SELECT application_name,state,wait_event_type,wait_event,count(*) AS connections FROM pg_stat_activity WHERE datname=current_database() GROUP BY application_name,state,wait_event_type,wait_event"
                )
            ).mappings()
        )
        sizes = list(
            db.execute(
                text(
                    "SELECT relname,pg_total_relation_size(relid) AS total_bytes,pg_indexes_size(relid) AS index_bytes FROM pg_stat_user_tables WHERE schemaname=current_schema() AND (relname LIKE 'source_staged_%' OR relname='unity_provider_quota') ORDER BY relname"
                )
            ).mappings()
        )
        counters = dict(
            db.execute(
                text(
                    "SELECT xact_commit,xact_rollback,blks_read,blks_hit,tup_inserted,tup_updated,tup_deleted,temp_bytes,deadlocks,stats_reset FROM pg_stat_database WHERE datname=current_database()"
                )
            )
            .mappings()
            .one()
        )
    processes = subprocess.check_output(
        ["ps", "-Ao", "pid,ppid,rss,pcpu,time,args"], text=True
    )
    owned = [
        line
        for line in processes.splitlines()
        if re.search(r"\s-m scripts\.sync_workers?(?:\s|$)", line)
    ]
    payload = {
        "at_unix": time(),
        "identity": identity,
        "run": dict(run),
        "staging": dict(stage) if stage else None,
        "children": [dict(r) for r in children],
        "connections": [dict(r) for r in activity],
        "disk": [dict(r) for r in sizes],
        "database_cumulative": counters,
        "worker_ps": owned,
        "settings": {
            "jobs": job_settings().model_dump(),
            "staging": unity_staging_settings().model_dump(),
            "database": database_settings().model_dump(),
        },
        "notes": [
            "Global DB counters include observers/API/heartbeats. Do not reset them.",
            "Process RSS can include shared pages. ps is an OS snapshot, not peak memory.",
            "Keep every scan_telemetry log across coordinator and child attempts.",
        ],
    }
    args.output.write_text(json.dumps(payload, indent=2, default=str))
    # Terminal captures always create an analysis artifact; absent workload/validity manifests stay incomparable.
    if run["status"] not in {"queued", "running"}:
        from app.source_systems.benchmark_reporting import analyze_run

        with SessionLocal() as db:
            analyze_run(
                db,
                args.run_id,
                args.output.parent / "performance",
                raw_evidence=str(args.output),
            )


if __name__ == "__main__":
    main()
