"""Operator-invoked bounded cleanup for expired assistant investigation rows."""

from sqlalchemy import delete, exists, select

from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import SessionLocal

from .model import Investigation, InvestigationEvidence, InvestigationFindingSet
from .service import now

MAX_ROWS_PER_TABLE = 500


def purge_expired(limit: int = MAX_ROWS_PER_TABLE) -> dict[str, int]:
    """Delete expired child receipts before their context, one bounded transaction at a time."""
    if not 1 <= limit <= MAX_ROWS_PER_TABLE:
        raise ValueError("limit must be between 1 and 500")
    counts: dict[str, int] = {}
    with SessionLocal() as db, db.begin():
        # Expiry of private context is routine housekeeping, not a person's decision.
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        cutoff = now()
        for label, model in (
            ("evidence", InvestigationEvidence),
            ("finding_sets", InvestigationFindingSet),
            ("investigations", Investigation),
        ):
            query = select(model.id).where(model.expires_at <= cutoff)
            if model is Investigation:
                # Wait for bounded child passes rather than cascading an unbounded parent delete.
                query = query.where(
                    ~exists(
                        select(InvestigationEvidence.id).where(
                            InvestigationEvidence.investigation_id == Investigation.id
                        )
                    ),
                    ~exists(
                        select(InvestigationFindingSet.id).where(
                            InvestigationFindingSet.investigation_id == Investigation.id
                        )
                    ),
                )
            ids = list(
                db.scalars(query.order_by(model.expires_at, model.id).limit(limit))
            )
            if ids:
                db.execute(delete(model).where(model.id.in_(ids)))
            counts[label] = len(ids)
    return counts


if __name__ == "__main__":
    # Schedule this command with the deployment's existing operator tooling.
    print(purge_expired())
