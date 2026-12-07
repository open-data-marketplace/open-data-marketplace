"""Shared PostgreSQL admission bounds active provider work rather than request frequency."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import delete, func, select

from app.agent import admission, conversations
from app.agent.model import AgentGenerationLease, AgentMessage
from app.agent.schemas import ChatEvent
from app.agent.settings import AgentSettings
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app
from app.semantic_index.retrieval import factory
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture
def capacity_accounts():
    # Own all test leases and users without resetting anyone else's catalogue.
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AgentGenerationLease)) == 0
        users = [
            User(username="capacity-" + uuid4().hex, email="", password="unused")
            for _ in range(2)
        ]
        db.add_all(users)
        db.commit()
        ids = [user.id for user in users]
    try:
        yield ids
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(AgentGenerationLease).where(
                    AgentGenerationLease.principal_id.in_(ids)
                )
            )
            db.execute(delete(User).where(User.id.in_(ids)))


def test_parallel_admission_never_exceeds_personal_or_global_capacity(
    capacity_accounts,
):
    # Independent SQL transactions contend for one shared budget, with no process-local mutex.
    settings = AgentSettings(max_concurrent_per_user=2, max_concurrent_global=3)

    def attempt(number):
        # Successful reservations remain active until the whole concurrent batch has completed.
        try:
            admission.reserve(str(uuid4()), capacity_accounts[number % 2], settings)
            return 200
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(40)))
    assert results.count(200) == 3 and results.count(429) == 37
    with SessionLocal() as db:
        leases = list(db.scalars(select(AgentGenerationLease)))
        assert len(leases) == 3
        assert all(
            sum(lease.principal_id == user for lease in leases) <= 2
            for user in capacity_accounts
        )


def test_expired_worker_lease_recovers_and_stale_cleanup_is_safe(capacity_accounts):
    # A stopped process loses its slot after the bounded lease, and old cleanup cannot delete a new lease.
    settings = AgentSettings(max_concurrent_global=1)
    old, new = str(uuid4()), str(uuid4())
    admission.reserve(old, capacity_accounts[0], settings)
    with pytest.raises(HTTPException) as error:
        admission.reserve(new, capacity_accounts[1], settings)
    assert error.value.status_code == 429
    with SessionLocal() as db, db.begin():
        now = db.scalar(select(func.timezone("UTC", func.clock_timestamp())))
        assert now is not None
        db.get_one(AgentGenerationLease, old).expires_at = now - timedelta(seconds=1)
    admission.reserve(new, capacity_accounts[1], settings)
    admission.release(old)
    with SessionLocal() as db:
        assert db.get(AgentGenerationLease, new) is not None
    admission.release(new)
    admission.release(new)


def test_user_deletion_cannot_free_still_running_generation(capacity_accounts):
    # Deleting a profile or its cascading conversations must not admit overlapping provider work.
    lease = str(uuid4())
    settings = AgentSettings(max_concurrent_global=1)
    admission.reserve(lease, capacity_accounts[0], settings)
    with SessionLocal() as db, db.begin():
        db.execute(delete(User).where(User.id == capacity_accounts[0]))
    with pytest.raises(HTTPException) as error:
        admission.reserve(str(uuid4()), capacity_accounts[1], settings)
    assert error.value.status_code == 429
    admission.release(lease)


def test_api_limits_span_conversations_and_users_and_release_after_sse(
    capacity_accounts, monkeypatch
):
    async def scenario():
        # Keep three real HTTP streams active while later requests exercise personal and global rejection.
        settings = AgentSettings(
            api_key=SecretStr("test-only"),
            max_concurrent_per_user=2,
            max_concurrent_global=3,
        )
        monkeypatch.setattr("app.agent.router.agent_settings", lambda: settings)
        monkeypatch.setitem(app.state._state, "agent_model", object())
        identifiers = [
            [conversations.create(user).id for _ in range(3)]
            for user in capacity_accounts
        ]
        active = 0
        started = [asyncio.Event() for _ in range(3)]
        release = asyncio.Event()

        async def stream(state, message, model, scope, page_context):
            # Admission has committed and returned its connection before provider work begins.
            nonlocal active
            assert scope == "marketplace"
            assert page_context is None
            active += 1
            started[active - 1].set()
            try:
                await release.wait()
                yield ChatEvent(
                    type="message_completed",
                    conversation_id=state.conversation_id,
                    message_id=message.id,
                    sequence=1,
                    text="Done",
                )
            finally:
                active -= 1

        monkeypatch.setattr("app.agent.router.stream_message", stream)
        previous = app.dependency_overrides.copy()
        app.dependency_overrides[factory.get_retrieval_service] = lambda: MagicMock()
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Marketplace-CSRF": "1"},
            ) as client:

                async def post(user, conversation):
                    # Signed account identity, rather than conversation or caller headers, selects the personal budget.
                    return await client.post(
                        f"/agent/conversations/{conversation}/messages",
                        headers={
                            "Cookie": f"{SESSION_COOKIE}={create_session_token(user)}"
                        },
                        json={"message": "Find data", "request_id": str(uuid4())},
                    )

                tasks = []
                try:
                    for number in range(2):
                        tasks.append(
                            asyncio.create_task(
                                post(capacity_accounts[0], identifiers[0][number])
                            )
                        )
                        await asyncio.wait_for(started[number].wait(), 10)
                    personal = await post(capacity_accounts[0], identifiers[0][2])
                    assert (
                        personal.status_code == 429
                        and personal.headers["Retry-After"] == "5"
                    )
                    tasks.append(
                        asyncio.create_task(
                            post(capacity_accounts[1], identifiers[1][0])
                        )
                    )
                    await asyncio.wait_for(started[2].wait(), 10)
                    global_response = await post(
                        capacity_accounts[1], identifiers[1][1]
                    )
                    assert global_response.status_code == 429
                    with SessionLocal() as db:
                        assert (
                            db.scalar(
                                select(func.count()).select_from(AgentGenerationLease)
                            )
                            == 3
                        )
                        assert not db.scalars(
                            select(AgentMessage).where(
                                AgentMessage.conversation_id.in_(
                                    [identifiers[0][2], identifiers[1][1]]
                                )
                            )
                        ).all()
                finally:
                    release.set()
                    responses = await asyncio.gather(*tasks)
                assert all(response.status_code == 200 for response in responses)
                with SessionLocal() as db:
                    assert (
                        db.scalar(
                            select(func.count()).select_from(AgentGenerationLease)
                        )
                        == 0
                    )
                assert (
                    await post(capacity_accounts[0], identifiers[0][2])
                ).status_code == 200
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)

    asyncio.run(scenario())
