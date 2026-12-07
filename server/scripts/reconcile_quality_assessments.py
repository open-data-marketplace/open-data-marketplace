"""Report current-assessment inconsistencies; replace them only with explicit --apply."""

import argparse
import json

from sqlalchemy import select

from app.assets.model import Asset
from app.audit.context import AuditContext, bind_audit_context
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.data_quality.reconciliation import reconcile_assessments


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after-id", type=int, default=0)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--asset-id", type=int, action="append")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if engine.dialect.name != "postgresql":
        parser.error("Reconciliation requires PostgreSQL")
    if args.after_id < 0 or not 1 <= args.limit <= 500:
        parser.error("Choose --after-id >= 0 and --limit between 1 and 500")
    if args.asset_id and (
        len(set(args.asset_id)) > args.limit or min(args.asset_id) <= 0
    ):
        parser.error("Choose positive --asset-id values within the batch limit")
    # A fresh transaction owns each bounded batch, including its audit attribution.
    with SessionLocal() as db:
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        identifiers = (
            sorted(set(args.asset_id))
            if args.asset_id
            else list(
                db.scalars(
                    select(Asset.id)
                    .where(Asset.id > args.after_id)
                    .order_by(Asset.id)
                    .limit(args.limit)
                )
            )
        )
        differences = (
            reconcile_assessments(db, identifiers, apply=args.apply)
            if identifiers
            else []
        )
        if args.apply:
            db.commit()
        else:
            db.rollback()
        print(
            json.dumps(
                {
                    "mode": "apply" if args.apply else "dry-run",
                    "checked": len(identifiers),
                    "next_after_id": max(identifiers) if identifiers else args.after_id,
                    "differences": differences,
                },
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
