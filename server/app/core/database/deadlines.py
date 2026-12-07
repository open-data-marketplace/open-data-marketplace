"""Per-statement PostgreSQL deadlines for bounded catalogue investigations."""

from sqlalchemy import Connection, Engine, Select, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext

_PREVIOUS_TIMEOUT = "marketplace_previous_statement_timeout"


def bounded(query: Select, milliseconds: int) -> Select:
    # Keep the deadline attached to the query even when execution happens in another helper.
    return query.execution_options(
        marketplace_statement_timeout_ms=max(1, milliseconds)
    )


@event.listens_for(Engine, "before_cursor_execute")
def _set_deadline(
    connection: Connection,
    cursor: DBAPICursor,
    statement: str,
    parameters: object,
    context: ExecutionContext,
    executemany: bool,
) -> None:
    # SET LOCAL cannot leak a tool-specific budget into the next pooled transaction.
    milliseconds = context.execution_options.get("marketplace_statement_timeout_ms")
    if milliseconds is not None:
        cursor.execute("SHOW statement_timeout")
        previous = cursor.fetchone()
        assert previous is not None
        connection.info[_PREVIOUS_TIMEOUT] = previous[0]
        cursor.execute(
            "SELECT set_config('statement_timeout', %s, true)",
            (f"{milliseconds}ms",),
        )


@event.listens_for(Engine, "after_cursor_execute")
def _restore_deadline(
    connection: Connection,
    cursor: DBAPICursor,
    statement: str,
    parameters: object,
    context: ExecutionContext,
    executemany: bool,
) -> None:
    # A separate cursor preserves the query's result set while restoring its previous budget.
    previous = connection.info.pop(_PREVIOUS_TIMEOUT, None)
    if previous is not None:
        raw = connection.connection.cursor()
        try:
            raw.execute("SELECT set_config('statement_timeout', %s, true)", (previous,))
        finally:
            raw.close()


@event.listens_for(Engine, "handle_error")
def _discard_deadline(context: ExceptionContext) -> None:
    # A timed-out transaction is aborted; rollback, not another statement, restores its settings.
    if (
        context.connection is not None
        and not context.connection.closed
        and not context.connection.invalidated
    ):
        context.connection.info.pop(_PREVIOUS_TIMEOUT, None)
