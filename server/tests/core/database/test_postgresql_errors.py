"""PostgreSQL SQLSTATEs distinguish safe transaction retries from ambiguous writes."""

from types import SimpleNamespace

import pytest
from psycopg.errors import (
    DeadlockDetected,
    LockNotAvailable,
    RaiseException,
    SerializationFailure,
    UniqueViolation,
)
from sqlalchemy.exc import DBAPIError

from app.core.database.errors import (
    INVARIANT_CONFLICT_STATES,
    RETRYABLE_TRANSACTION_STATES,
    disconnected,
    sqlstate,
)


class DriverFailure(RuntimeError):
    # A controlled driver failure models a disconnected libpq session without a live database.
    sqlstate: str | None
    connection: SimpleNamespace


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (UniqueViolation, "23505"),
        (LockNotAvailable, "55P03"),
        (DeadlockDetected, "40P01"),
        (SerializationFailure, "40001"),
        (RaiseException, "P0001"),
    ],
)
def test_native_driver_sqlstates_survive_sqlalchemy_wrapping(error, state):
    # Localized driver messages must never decide whether catalogue writes may be retried.
    original = error("private driver detail")
    assert sqlstate(original) == state
    assert sqlstate(DBAPIError("private SQL", {}, original)) == state


def test_unique_and_invariant_failures_are_not_transaction_retries():
    # Duplicate identities and publication guards are conflicts, not permission to replay a write.
    assert RETRYABLE_TRANSACTION_STATES == {"55P03", "40P01", "40001"}
    assert INVARIANT_CONFLICT_STATES == {"55P03", "40P01", "40001", "P0001"}
    assert "23505" not in RETRYABLE_TRANSACTION_STATES


@pytest.mark.parametrize(
    ("state", "invalidated", "closed", "expected"),
    [
        ("08006", False, False, True),
        (None, True, False, True),
        (None, False, True, True),
        ("40001", False, False, False),
        ("23505", False, False, False),
    ],
)
def test_disconnected_writes_are_distinct_from_known_transaction_abort(
    state, invalidated, closed, expected
):
    # A transport loss may follow a committed write and cannot be treated as an ordinary retry.
    original = DriverFailure("private driver detail")
    original.sqlstate = state
    original.connection = SimpleNamespace(closed=closed)
    error = DBAPIError("private SQL", {}, original, connection_invalidated=invalidated)
    assert disconnected(error) is expected
