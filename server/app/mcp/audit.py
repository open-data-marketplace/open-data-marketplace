"""MCP usage receipts identify callers without retaining questions or metadata payloads."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from time import perf_counter
from uuid import uuid4

import anyio
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.authorization.principal import AgentPrincipal, Principal
from app.core.database.session import SessionLocal
from app.external_agents.model import AgentInvocation
from app.external_agents.permissions import WRITE_TOOLS


@dataclass(frozen=True)
class CallerSnapshot:
    # Copy identity before execution so rollback, profile edits or deletion cannot change attribution.
    caller_kind: str
    agent_id: int | None = None
    credential_id: int | None = None
    agent_name: str | None = None
    domain_id: int | None = None
    username: str | None = None
    email: str | None = None


def snapshot(actor: Principal) -> CallerSnapshot:
    # Agents retain their stable identity; frontend sessions retain their verified user profile.
    if isinstance(actor, AgentPrincipal):
        return CallerSnapshot(
            caller_kind="agent",
            agent_id=actor.agent_id,
            credential_id=actor.credential_id,
            agent_name=actor.name,
            domain_id=actor.domain_id,
        )
    return CallerSnapshot(
        caller_kind="user", username=actor.username, email=actor.email
    )


@contextmanager
def invocation_log(
    actor: Principal | CallerSnapshot,
    tool_name: str,
    action: str | None = None,
    correlation_id: str | None = None,
    *,
    business_session: Session | None = None,
) -> Iterator[None]:
    # Successful mutations carry their receipt in the same commit; other attempts log independently.
    caller = actor if isinstance(actor, CallerSnapshot) else snapshot(actor)
    reference = correlation_id or uuid4().hex
    tool = tool_name
    invoked_at = datetime.now(UTC).replace(tzinfo=None)
    started = perf_counter()
    status = 200
    committed = False
    staged = False

    def receipt(code: int) -> AgentInvocation:
        # Receipts contain attribution and outcome only, never arguments or returned catalogue content.
        return AgentInvocation(
            caller_kind=caller.caller_kind,
            agent_id=caller.agent_id,
            credential_id=caller.credential_id,
            agent_name=caller.agent_name,
            domain_id=caller.domain_id,
            username=caller.username,
            email=caller.email,
            tool_name=tool,
            action=action,
            correlation_id=reference,
            outcome="succeeded" if code < 400 else "denied" if code < 500 else "failed",
            status_code=code,
            duration_ms=int((perf_counter() - started) * 1000),
            created_at=invoked_at,
        )

    def before_commit(db: Session) -> None:
        # Only the outer business commit can certify a durable mutation; savepoints cannot.
        nonlocal staged
        if not committed and not staged and not db.in_nested_transaction():
            db.add(receipt(200))
            staged = True

    def after_commit(db: Session) -> None:
        # Remember durable work even if response construction or cancellation fails afterwards.
        nonlocal committed
        if staged and not db.in_nested_transaction():
            committed = True

    def after_rollback(db: Session) -> None:
        # A failed commit must not suppress the independent failure receipt or a later successful commit.
        nonlocal staged
        if not db.in_nested_transaction():
            staged = False

    # Access-request preparation also persists review evidence, even before submission starts approval.
    atomic = isinstance(business_session, Session) and tool in (
        *WRITE_TOOLS,
        "data_product_execute_access_request",
    )
    listeners = (
        ("before_commit", before_commit),
        ("after_commit", after_commit),
        ("after_rollback", after_rollback),
    )
    if atomic:
        for name, listener in listeners:
            event.listen(business_session, name, listener)
    try:
        yield
    except HTTPException as error:
        status = error.status_code
        if committed:
            raise committed_outcome(reference) from None
        raise
    except BaseException as error:
        status = 500
        if committed and isinstance(error, Exception):
            raise committed_outcome(reference) from None
        raise
    finally:
        if atomic:
            for name, listener in listeners:
                event.remove(business_session, name, listener)
        # Release the operation's checkout (and roll back unfinished work) before borrowing one for its receipt.
        if business_session is not None:
            business_session.close()
        if not committed:
            with SessionLocal() as audit_db:
                # Closing failed business work first prevents logging from committing it or exhausting the pool.
                audit_db.add(receipt(status))
                audit_db.commit()


def committed_outcome(reference: str) -> HTTPException:
    # A response failure after durable work must never instruct callers to repeat a non-idempotent mutation.
    return HTTPException(
        409,
        {
            "code": "mutation_committed",
            "correlation_id": reference,
            "outcome": "committed",
        },
    )


@asynccontextmanager
async def independent_read_log(
    caller: CallerSnapshot, tool_name: str, correlation_id: str
) -> AsyncIterator[None]:
    # Read receipts keep the original outcome rules without an outer business transaction.
    manager = invocation_log(caller, tool_name, correlation_id=correlation_id)
    manager.__enter__()
    try:
        yield
    except BaseException as error:
        # Cancellation must not abandon the required failure receipt; SQL stays off the event loop.
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(
                partial(manager.__exit__, type(error), error, error.__traceback__)
            )
        raise
    else:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(partial(manager.__exit__, None, None, None))
