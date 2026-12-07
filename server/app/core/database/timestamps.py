"""Narrow timestamp preservation for non-editorial bookkeeping updates."""

from collections.abc import Iterator
from contextlib import contextmanager

from psycopg.pq import TransactionStatus
from sqlalchemy import text
from sqlalchemy.orm import Session


@contextmanager
def preserve_updated_at(db: Session) -> Iterator[None]:
    # Keep this transaction-local switch scoped to an explicit flush, never a whole workflow.
    connection = db.connection()
    previous = connection.scalar(
        text("SELECT current_setting('marketplace.preserve_updated_at', true)")
    )
    connection.execute(
        text("SELECT set_config('marketplace.preserve_updated_at', 'on', true)")
    )
    try:
        yield
    finally:
        # A failed ORM flush requires rollback, which also removes the transaction-local setting.
        # Services can roll back or invalidate their connection inside the scope; never mask that failure or revive its transaction.
        if (
            db.is_active
            and not connection.closed
            and not connection.invalidated
            and connection.in_transaction()
        ):
            driver = connection.connection.driver_connection
            if (
                getattr(getattr(driver, "info", None), "transaction_status", None)
                != TransactionStatus.INERROR
            ):
                connection.execute(
                    text(
                        "SELECT set_config('marketplace.preserve_updated_at', :value, true)"
                    ),
                    {"value": previous or ""},
                )
