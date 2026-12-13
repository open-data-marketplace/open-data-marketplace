"""Client-owned deadlines for read-only Source System PostgreSQL connections."""

from collections.abc import Callable
from time import monotonic

import psycopg
from psycopg import waiting
from psycopg.abc import PQGen
from psycopg.pq.abc import PGconn
from psycopg.rows import RowFactory, dict_row

from app.connectors.errors import ConnectorCancelledError, ConnectorTimeoutError


class SourceConnection(psycopg.Connection[dict[str, object]]):
    def __init__(
        self,
        pgconn: PGconn,
        row_factory: RowFactory[dict[str, object]] = dict_row,
    ) -> None:
        # The application database keeps its ordinary driver; only external Source connections use these bounds.
        super().__init__(pgconn, row_factory)
        self.operation_seconds = 30.0
        self.deadline = monotonic() + 300.0
        self.cancelled: Callable[[], bool] = lambda: False

    def wait[T](
        self, gen: PQGen[T], interval: float = 0.1, timeout: float | None = None
    ) -> T:
        # Keep synchronous Psycopg semantics while checking cancellation even when the source sends no bytes.
        started = monotonic()
        deadline = min(self.deadline, started + self.operation_seconds)
        if timeout is not None:
            deadline = min(deadline, started + timeout)

        def checkpoint() -> None:
            # A remote statement timeout or cancel acknowledgement cannot overrule the application's own deadline.
            try:
                cancelled = self.cancelled()
            except BaseException:
                # Ownership callbacks may raise when a heartbeat learns that a Source revoked this worker.
                self.pgconn.finish()
                raise
            if cancelled:
                raise ConnectorCancelledError()
            if monotonic() >= deadline:
                raise ConnectorTimeoutError()

        def checked() -> PQGen[T]:
            # Psycopg resumes this generator on socket readiness and on each bounded polling interval.
            try:
                checkpoint()
                state = next(gen)
                while True:
                    ready = yield state
                    checkpoint()
                    state = gen.send(ready)
            except StopIteration as result:
                checkpoint()
                return result.value
            finally:
                gen.close()

        guarded = checked()
        try:
            return waiting.wait(
                guarded, self.pgconn.socket, interval=min(interval or 0.1, 0.1)
            )
        except (ConnectorCancelledError, ConnectorTimeoutError, KeyboardInterrupt):
            # Close locally in the driver's owning thread; do not wait for an untrusted server to acknowledge cancellation.
            self.pgconn.finish()
            raise
        finally:
            guarded.close()
