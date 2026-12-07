"""Execution fences with explicit session or transaction lifetimes."""

from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import Connection, text


def advisory_key(name: str) -> int:
    # Stable signed keys let independent workers agree on the same logical resource.
    return int.from_bytes(sha256(name.encode()).digest()[:8], "big", signed=True)


def lock_transaction(connection: Connection, name: str) -> None:
    # Protect a whole mutable population, including rows inserted by a competing transaction.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": advisory_key(name)}
    )


@dataclass(frozen=True)
class AdvisoryLock:
    connection: Connection
    key: int
    backend_pid: int

    @classmethod
    def acquire(cls, connection: Connection, name: str) -> "AdvisoryLock | None":
        # Capture the owning backend in the acquisition query; a reconnect cannot inherit it.
        key = advisory_key(name)
        row = connection.execute(
            text("SELECT pg_backend_pid(), pg_try_advisory_lock(:key)"),
            {"key": key},
        ).one()
        return cls(connection, key, row[0]) if row[1] else None

    def owned(self) -> bool:
        # PostgreSQL splits a bigint advisory key into unsigned high and low words.
        if self.connection.closed or self.connection.invalidated:
            return False
        return bool(
            self.connection.scalar(
                text(
                    "SELECT pg_backend_pid() = :pid AND EXISTS ("
                    "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' "
                    "AND pid = :pid AND granted AND objsubid = 1 "
                    "AND classid::bigint = :high AND objid::bigint = :low)"
                ),
                {
                    "pid": self.backend_pid,
                    "high": (self.key >> 32) & 0xFFFFFFFF,
                    "low": self.key & 0xFFFFFFFF,
                },
            )
        )

    def release(self) -> None:
        # Never return an uncertain lock-bearing session to the connection pool.
        try:
            if not self.owned() or not self.connection.scalar(
                text("SELECT pg_advisory_unlock(:key)"), {"key": self.key}
            ):
                raise RuntimeError("Execution lock was lost")
        except BaseException:
            self.connection.invalidate()
            raise
