import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import Connection, Engine

from app.core.database.locks import AdvisoryLock

from .errors import IndexingCode, IndexingError


async def offload[T](call: Callable[[], T]) -> T:
    """Drain synchronous transactions on cancellation before releasing their resources."""
    task = asyncio.create_task(asyncio.to_thread(call))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
        if not task.cancelled():
            task.result()
        raise


def execution_name(database: str, entity_type: str, entity_id: int) -> str:
    return (
        "semantic:"
        + sha256(f"{database}:{entity_type}:{entity_id}".encode()).hexdigest()[:48]
    )


@dataclass
class EntityLease:
    connection: Connection
    name: str
    lock: AdvisoryLock

    def require_owner(self) -> None:
        if not self.lock.owned():
            raise IndexingError(IndexingCode.CLAIM_LOST)

    def close(self) -> None:
        try:
            self.lock.release()
        except Exception as error:
            raise IndexingError(IndexingCode.CLAIM_LOST) from error
        finally:
            self.connection.close()


def acquire_lease(engine: Engine, entity_type: str, entity_id: int) -> EntityLease:
    """Fence different jobs and recovered claims for the same entity across external I/O."""
    connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    name = execution_name(engine.url.database or "", entity_type, entity_id)
    try:
        lock = AdvisoryLock.acquire(connection, name)
        if lock is None:
            raise IndexingError(IndexingCode.BUSY, retryable=True)
        return EntityLease(connection, name, lock)
    except BaseException:
        connection.close()
        raise
