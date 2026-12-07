"""Live, credential-free progress for interactive seed commands."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter


def announce(subject: str) -> None:
    # Flush each subject immediately so SSH terminals show work before a transaction commits.
    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    print(f"{timestamp} [seed] {subject}", flush=True)


@contextmanager
def seed_stage(subject: str) -> Iterator[None]:
    # Report stage boundaries without capturing exceptions, row contents or credentials.
    started = perf_counter()
    announce(f"START {subject}")
    completed = False
    try:
        yield
        completed = True
    finally:
        status = "DONE" if completed else "FAILED"
        announce(f"{status} {subject} ({perf_counter() - started:.1f}s)")
