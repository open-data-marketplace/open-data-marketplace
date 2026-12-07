"""Private health checks and the one-shot Compose migration operation."""

import json
import os
import sys
from pathlib import Path
from time import monotonic
from urllib.error import URLError
from urllib.request import urlopen

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


def database_ready() -> bool:
    """Check the application's own pool and credentials with a small query budget."""
    from app.core.database.session import engine

    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL statement_timeout = '1000ms'"))
            return connection.scalar(text("SELECT 1")) == 1
    except SQLAlchemyError:
        return False


def record_worker_progress() -> None:
    """Update the worker's local receipt only after a successful durable queue poll."""
    if not (path := os.getenv("ODM_WORKER_PROGRESS_FILE")):
        return
    receipt = Path(path)
    pending = receipt.with_suffix(".tmp")
    pending.write_text(str(monotonic()), encoding="ascii")
    pending.replace(receipt)


def worker_ready() -> bool:
    """Require fresh worker progress as well as a connection to its database."""
    try:
        receipt = Path(os.environ["ODM_WORKER_PROGRESS_FILE"])
        maximum = float(os.getenv("ODM_WORKER_MAX_IDLE_SECONDS", "180"))
        age = monotonic() - float(receipt.read_text(encoding="ascii"))
    except (OSError, KeyError, ValueError):
        return False
    return 0 <= age < maximum <= 3600 and database_ready()


def queue_status() -> bool:
    """Report bounded queue depth and oldest sampled enqueue age to operators."""
    from app.core.database.session import engine

    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL statement_timeout = '1000ms'"))
            result = (
                connection.execute(
                    text(
                        """
                    WITH sample AS (
                        SELECT status, created_at FROM source_system_sync_run
                        WHERE status IN ('queued', 'running')
                        ORDER BY created_at, id LIMIT 1001
                    )
                    SELECT count(*) FILTER (WHERE status = 'queued') AS queued,
                           count(*) FILTER (WHERE status = 'running') AS running,
                           count(*) = 1001 AS capped,
                           EXTRACT(epoch FROM now() - min(created_at)
                               FILTER (WHERE status = 'queued'))::integer AS oldest_queued_seconds
                    FROM sample
                    """
                    )
                )
                .mappings()
                .one()
            )
            print(json.dumps(dict(result)))
            return True
    except SQLAlchemyError:
        print('{"status":"queue_unavailable"}')
        return False


def migrate() -> bool:
    """Serialize release migration and leave revision bookkeeping read-only to runtime."""
    from alembic import command
    from alembic.config import Config

    from app.core.database.migrations import require_current_revision
    from app.core.database.session import engine

    try:
        with engine.connect() as lock:
            lock.execute(text("SELECT pg_advisory_lock(486273319)"))
            try:
                command.upgrade(Config("alembic.ini"), "head")
                require_current_revision()
                lock.execute(
                    text(
                        "REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM odm_runtime"
                    )
                )
                lock.commit()
            finally:
                lock.execute(text("SELECT pg_advisory_unlock(486273319)"))
    except Exception:  # noqa: BLE001 -- preserve a sanitized one-shot failure on driver or schema errors
        print(
            "ODM migration failed. Check database TLS, migration authority and revision.",
            file=sys.stderr,
        )
        return False
    print("ODM migration complete")
    return True


def main() -> int:
    """Expose only fixed checks to the container health commands."""
    if len(sys.argv) != 2:
        return 64
    operation = sys.argv[1]
    if operation == "migrate":
        return int(not migrate())
    if operation == "queue":
        return int(not queue_status())
    if operation == "worker":
        return int(not worker_ready())
    if operation == "api":
        try:
            with urlopen("http://127.0.0.1:8000/ready", timeout=4) as response:
                return int(response.status != 200)
        except (URLError, TimeoutError):
            return 1
    return 64


if __name__ == "__main__":
    sys.exit(main())
