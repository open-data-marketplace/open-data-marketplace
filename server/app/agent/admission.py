"""Reserve bounded generation capacity across conversations and API workers."""

import math
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.database.session import SessionLocal
from app.semantic_index.indexing.resources import offload

from .model import AgentGenerationCapacity, AgentGenerationLease
from .settings import AgentSettings


def reserve(identifier: str, principal_id: int, settings: AgentSettings) -> None:
    # Lock one shared admission row, count active leases, and reserve in the same short transaction.
    try:
        with SessionLocal() as db, db.begin():
            if db.get(AgentGenerationCapacity, 1, with_for_update=True) is None:
                raise HTTPException(
                    503,
                    "Marketplace AI capacity is not initialized; run database migrations",
                )
            now = db.scalar(select(func.timezone("UTC", func.clock_timestamp())))
            if now is None:
                raise HTTPException(503, "Marketplace AI capacity is unavailable")
            # Crashed workers cannot hold capacity forever; live work has a shorter absolute deadline.
            db.execute(
                delete(AgentGenerationLease).where(
                    AgentGenerationLease.expires_at <= now
                )
            )
            total = (
                db.scalar(select(func.count()).select_from(AgentGenerationLease)) or 0
            )
            personal = (
                db.scalar(
                    select(func.count())
                    .select_from(AgentGenerationLease)
                    .where(AgentGenerationLease.principal_id == principal_id)
                )
                or 0
            )
            if (
                total >= settings.max_concurrent_global
                or personal >= settings.max_concurrent_per_user
            ):
                raise HTTPException(
                    429,
                    "Marketplace AI generation capacity is busy. Wait for an active response to finish and retry.",
                    headers={"Retry-After": "5", "Cache-Control": "no-store"},
                )
            db.add(
                AgentGenerationLease(
                    id=identifier,
                    principal_id=principal_id,
                    expires_at=now + timedelta(seconds=settings.timeout_seconds + 30),
                )
            )
    except SQLAlchemyError:
        raise HTTPException(
            503, "Marketplace AI capacity is unavailable; please retry"
        ) from None


def release(identifier: str) -> None:
    # Release only this request's lease; retries cannot remove another request's capacity claim.
    try:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(AgentGenerationLease).where(
                    AgentGenerationLease.id == identifier
                )
            )
    except SQLAlchemyError:
        raise HTTPException(
            503, "Marketplace AI capacity could not be released; please retry later"
        ) from None


class GenerationAdmission:
    def __init__(self) -> None:
        # Allocate the identity before SQL so cancellation during reservation can still clean it up.
        self.identifier: str | None = None
        self.deadline = 0.0
        self.close_generation: Callable[[], Awaitable[None]] | None = None

    async def acquire(self, principal_id: int, settings: AgentSettings) -> None:
        # Setup time consumes the generation deadline rather than extending a live lease indefinitely.
        identifier = str(uuid4())
        self.identifier = identifier
        self.deadline = monotonic() + settings.timeout_seconds
        await offload(lambda: reserve(identifier, principal_id, settings))

    def remaining_seconds(self) -> int:
        # The provider must stop before the database lease becomes eligible for crash recovery.
        remaining = math.floor(self.deadline - monotonic())
        if remaining < 1:
            raise HTTPException(
                503, "Marketplace AI timed out before generation; please retry"
            )
        return remaining


async def generation_admission() -> AsyncGenerator[GenerationAdmission, None]:
    # Request-scoped teardown runs after SSE, including disconnects and failures before iteration starts.
    admission = GenerationAdmission()
    try:
        yield admission
    finally:
        try:
            if admission.close_generation is not None:
                await admission.close_generation()
        finally:
            identifier = admission.identifier
            if identifier is not None:
                await offload(lambda: release(identifier))


GenerationAdmissionDependency = Annotated[
    GenerationAdmission, Depends(generation_admission, scope="request")
]


@contextmanager
def synchronous_generation(
    principal_id: int, settings: AgentSettings
) -> Iterator[None]:
    # Drafts and durable reviews consume the same cross-worker capacity as Marketplace AI conversations.
    identifier = str(uuid4())
    reserve(identifier, principal_id, settings)
    try:
        yield
    finally:
        release(identifier)
