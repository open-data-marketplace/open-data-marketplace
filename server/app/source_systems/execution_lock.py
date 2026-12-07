"""Connection-scoped PostgreSQL fencing across source I/O, without a transaction."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from hashlib import sha256
from time import monotonic, sleep

from fastapi import HTTPException
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from app.core.database.locks import AdvisoryLock


@contextmanager
def source_execution_lock(
    db: Session, source_id: int, *, wait_seconds: float = 0
) -> Generator[Callable[[], None]]:
    bind = db.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    database = engine.url.database or ""
    name = "metadata:" + sha256(f"{database}:{source_id}".encode()).hexdigest()[:48]
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        deadline = monotonic() + wait_seconds
        lock = AdvisoryLock.acquire(connection, name)
        # Deletion can wait for a competing configuration change before taking any source row locks.
        while lock is None and (remaining := deadline - monotonic()) > 0:
            sleep(min(0.1, remaining))
            lock = AdvisoryLock.acquire(connection, name)
        if lock is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Another source operation is still finishing. Retry deletion shortly."
                    if wait_seconds > 0
                    else "Source execution is still owned by another worker"
                ),
            )

        def require_owner() -> None:
            if not lock.owned():
                raise RuntimeError("Source execution lock was lost")

        def fence_commit(session: Session) -> None:
            # A disconnected execution fence must fail before repository writes become durable.
            require_owner()

        event.listen(db, "before_commit", fence_commit)
        try:
            yield require_owner
        finally:
            event.remove(db, "before_commit", fence_commit)
            lock.release()
