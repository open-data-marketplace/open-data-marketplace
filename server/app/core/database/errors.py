"""Classify PostgreSQL failures without retrying ambiguous committed writes."""

from sqlalchemy.exc import DBAPIError

RETRYABLE_TRANSACTION_STATES = frozenset({"55P03", "40P01", "40001"})
INVARIANT_CONFLICT_STATES = RETRYABLE_TRANSACTION_STATES | {"P0001"}


def sqlstate(error: BaseException) -> str | None:
    # Driver SQLSTATEs survive SQLAlchemy wrapping and do not depend on localized messages.
    original = error.orig if isinstance(error, DBAPIError) else error
    return getattr(original, "sqlstate", None)


def disconnected(error: DBAPIError) -> bool:
    # A lost connection is ambiguous for writes, unlike an explicitly aborted transaction.
    state = sqlstate(error)
    return (
        error.connection_invalidated
        or (state is not None and state.startswith("08"))
        or bool(getattr(getattr(error.orig, "connection", None), "closed", False))
    )
