"""Bounded retention for completed Unity discovery; recoverable work never expires here."""

import argparse
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.database import model_registry as _models  # noqa: F401
from app.core.database.session import SessionLocal
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedDiscovery
from app.unity_catalog.sync.staging_store import (
    cleanup_staging,
    manage_retained_staging,
)


def main() -> None:
    # Dry-run is the default; operators explicitly choose deletion and an age/transaction budget.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--older-than-days", type=int, default=7)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--max-batches", type=int, default=100)
    parser.add_argument("--apply", action="store_true")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--resume-run", type=int)
    action.add_argument("--abandon-run", type=int)
    args = parser.parse_args()
    if args.resume_run is not None or args.abandon_run is not None:
        if args.apply:
            manage_retained_staging(
                SessionLocal,
                args.resume_run or args.abandon_run,
                resume=args.resume_run is not None,
            )
            print(
                "Retained run updated; queue and authorization guards remain in force."
            )
        else:
            print("Dry run: no retained work was resumed or abandoned.")
        return
    if (
        not 1 <= args.older_than_days <= 3650
        or not 1 <= args.batch_size <= 1000
        or not 1 <= args.max_batches <= 10000
    ):
        parser.error("Invalid retention age or transaction budget")
    before = datetime.now(UTC).replace(tzinfo=None) - timedelta(
        days=args.older_than_days
    )
    with SessionLocal() as db:
        eligible = (
            db.scalar(
                select(func.count(StagedDiscovery.run_id))
                .join(
                    SourceSystemSyncRun,
                    SourceSystemSyncRun.id == StagedDiscovery.run_id,
                )
                .where(
                    StagedDiscovery.phase.in_(["finished", "abandoned"]),
                    StagedDiscovery.updated_at < before,
                    SourceSystemSyncRun.status.in_(
                        ["succeeded", "partially_succeeded", "failed", "cancelled"]
                    ),
                )
            )
            or 0
        )
    print(f"Eligible completed runs: {eligible}")
    if not args.apply:
        return
    # Each iteration commits one bounded chunk and rechecks terminal state under the source-first locks.
    deleted = 0
    for _ in range(args.max_batches):
        count = cleanup_staging(SessionLocal, before, args.batch_size)
        deleted += count
        if not count:
            break
    print(f"Removed staging records: {deleted}")


if __name__ == "__main__":
    main()
