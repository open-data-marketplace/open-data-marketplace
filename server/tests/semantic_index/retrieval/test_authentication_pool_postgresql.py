"""Real route dependencies must not reserve the pool while independent reads wait."""

import asyncio
import json
import socket
from collections import Counter
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event, Lock, get_ident
from time import monotonic
from uuid import uuid4

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from sqlalchemy import Engine, event, text
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from app.agent import conversations
from app.agent.router import router as agent_router
from app.core.config import DatabaseSettings
from app.core.database import session as database
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.semantic_index.indexing.resources import offload
from app.semantic_index.retrieval import factory
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.fakes import (
    SyntheticEmbedding,
    SyntheticVectorStore,
)
from app.semantic_index.retrieval.repository import MarketplaceRepository
from app.semantic_index.retrieval.router import router
from app.semantic_index.retrieval.schemas import RetrievalContext, RetrievalRequest
from app.semantic_index.retrieval.service import HybridRetrievalService
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.use_cases.model import UseCase
from app.users.model import User
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    database.engine.dialect.name != "postgresql"
    or not (database.engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)

purpose = ContextVar("pool_test_purpose", default="other")


@dataclass
class Gate:
    # Gates control arrival rather than relying on scheduling luck or slow production queries.
    count: int = 0
    started: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    lock: Lock = field(default_factory=Lock)

    def wait(self) -> None:
        with self.lock:
            self.count += 1
            if self.count == 5:
                self.started.set()
        if not self.release.wait(15):
            raise TimeoutError("Controlled request gate was not released")


@dataclass
class Metrics:
    lock: Lock = field(default_factory=Lock)
    active: dict[int, str] = field(default_factory=dict)
    transactions: dict[int, tuple[str, float]] = field(default_factory=dict)
    durations: list[tuple[str, float]] = field(default_factory=list)
    waits: list[tuple[str, float, bool]] = field(default_factory=list)
    attempts: Counter = field(default_factory=Counter)
    threads: dict[str, set[int]] = field(default_factory=dict)
    peak: int = 0

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "active_checkouts": dict(Counter(self.active.values())),
                "attempts": dict(self.attempts),
                "transaction_ages_ms": [
                    [role, (monotonic() - start) * 1000]
                    for role, start in self.transactions.values()
                ],
            }

    def summary(self) -> dict:
        with self.lock:
            return {
                "peak_checkouts": self.peak,
                "checkout_acquisition_ms": self.waits,
                "transaction_lifetime_ms": self.durations,
                "remaining_checkouts": len(self.active),
                "remaining_transactions": len(self.transactions),
                "maximum_session_sql_threads": max(
                    (len(threads) for threads in self.threads.values()), default=0
                ),
            }


@dataclass
class World:
    engine: Engine
    sessions: Callable[..., Session]
    metrics: Metrics
    app: FastAPI
    gate: Gate
    principal: int
    conversation: str
    observer: Engine
    application_name: str
    work_gate: Gate | None = None


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    # Both authentication and independent reads use one dedicated five-connection application pool.
    with isolated_catalogue("_authentication_pool_test") as (catalogue, _):
        label = "f03_" + uuid4().hex
        options = catalogue.url.query["options"]
        assert isinstance(options, str)
        url = catalogue.url.update_query_dict(
            {"options": options + f" -capplication_name={label}"}
        )
        engine = database.application_engine(
            url, DatabaseSettings(pool_size=5, max_overflow=0)
        )
        metrics, gate = Metrics(), Gate()
        observing = False

        class ObservedSession(Session):
            def connection(self, *args, **kwargs):
                # Include explicit Core acquisitions as well as first ORM reads in the same measurement.
                if not observing or self.info.get("measured"):
                    return super().connection(*args, **kwargs)
                self.info["measured"] = True
                self.info["measurement_id"] = uuid4().hex
                role = self.info["purpose"]
                token = purpose.set(role)
                start, failed = monotonic(), False
                with metrics.lock:
                    metrics.attempts[role] += 1
                    metrics.threads[self.info["measurement_id"]] = {get_ident()}
                try:
                    return super().connection(*args, **kwargs)
                except Exception:
                    failed = True
                    raise
                finally:
                    purpose.reset(token)
                    with metrics.lock:
                        metrics.waits.append(
                            (role, (monotonic() - start) * 1000, failed)
                        )

        sessions = sessionmaker(
            engine, class_=ObservedSession, autoflush=False, expire_on_commit=False
        )
        with sessions.begin() as db:
            reader = User(
                username="pool-reader",
                email="reader@example.test",
                password="fixture",
                role="guest",
            )
            db.add(reader)
            db.flush()
            domain = Domain(
                name="Pool domain", description="", functional_owner_id=reader.id
            )
            db.add(domain)
            db.flush()
            db.add(
                UseCase(
                    name="Pool beacon",
                    description="",
                    business_objective="",
                    type="offensive",
                    use_case_owner_id=reader.id,
                    domain_id=domain.id,
                    status="active",
                )
            )
            principal = reader.id
        monkeypatch.setattr(
            database,
            "SessionLocal",
            lambda: sessions(info={"purpose": "authentication"}),
        )
        monkeypatch.setattr(factory, "SessionLocal", database.SessionLocal)
        monkeypatch.setattr(
            conversations,
            "SessionLocal",
            lambda: sessions(info={"purpose": "conversation"}),
        )
        identifier = conversations.create(principal).id
        original_read = conversations.read
        finished = asyncio.Barrier(5)

        @event.listens_for(ObservedSession, "do_orm_execute")
        def acquisition(state: ORMExecuteState) -> None:
            state.session.connection()

        @event.listens_for(engine, "checkout")
        def checkout(_connection, record, _proxy) -> None:
            with metrics.lock:
                metrics.active[id(record)] = purpose.get()
                metrics.peak = max(metrics.peak, len(metrics.active))

        @event.listens_for(engine, "checkin")
        def checkin(_connection, record) -> None:
            with metrics.lock:
                metrics.active.pop(id(record))

        @event.listens_for(ObservedSession, "after_begin")
        def begin(db, transaction, _connection) -> None:
            _connection.info["measurement_id"] = db.info["measurement_id"]
            _connection.info["purpose"] = db.info["purpose"]
            with metrics.lock:
                metrics.transactions[id(transaction)] = (
                    db.info["purpose"],
                    monotonic(),
                )

        @event.listens_for(ObservedSession, "after_transaction_end")
        def end(_db, transaction) -> None:
            with metrics.lock:
                recorded = metrics.transactions.pop(id(transaction), None)
                if recorded is not None:
                    role, start = recorded
                    metrics.durations.append((role, (monotonic() - start) * 1000))

        app = FastAPI()
        app.include_router(router)
        app.include_router(agent_router)
        embedding = SyntheticEmbedding()
        app.state.embedding_service = embedding
        app.state.semantic_vector_store = SyntheticVectorStore(
            specification_from_embedding(embedding.info, "test_f03")
        )

        def service(request: Request):
            # Keep the real factory, repository and retrieval orchestration; gate only the work's start.
            instance = factory.get_retrieval_service(request)
            assert isinstance(instance, HybridRetrievalService)
            assert isinstance(instance.repository, MarketplaceRepository)
            instance.repository.sessions = lambda: sessions(
                info={"purpose": "repository"}
            )
            original = instance.search

            async def search(request: RetrievalRequest, context: RetrievalContext):
                assert isinstance(context, RetrievalContext)
                await offload(gate.wait)
                try:
                    return await original(request, context)
                finally:
                    await finished.wait()

            instance.search = search
            return instance

        app.dependency_overrides[factory.get_retrieval_service] = service

        def read(conversation_id: str, owner: int):
            gate.wait()
            return original_read(conversation_id, owner)

        monkeypatch.setattr(conversations, "read", read)
        observed = World(
            engine,
            sessions,
            metrics,
            app,
            gate,
            principal,
            identifier,
            catalogue,
            label,
        )
        paused: set[str] = set()

        @event.listens_for(engine, "after_cursor_execute")
        def sql_owner(connection, _cursor, statement, _parameters, _context, _many):
            # Retain real thread-owned repository transactions, not extra authentication sessions.
            identifier = connection.info["measurement_id"]
            work_gate = observed.work_gate
            with metrics.lock:
                metrics.threads[identifier].add(get_ident())
                assert len(metrics.threads[identifier]) == 1
                should_pause = (
                    work_gate is not None
                    and connection.info["purpose"] == "repository"
                    and identifier not in paused
                    and "users" in statement
                    and statement.lstrip().startswith("SELECT")
                )
                if should_pause:
                    paused.add(identifier)
            if should_pause:
                assert work_gate is not None
                work_gate.wait()

        try:
            observing = True
            yield observed
        finally:
            gate.release.set()
            app.dependency_overrides.clear()
            engine.dispose()


async def concurrent(world: World, agent: bool) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=world.app, raise_app_exceptions=False),
        base_url="http://test",
        cookies={SESSION_COOKIE: create_session_token(world.principal)},
    ) as client:

        async def request():
            if agent:
                return await client.get(f"/agent/conversations/{world.conversation}")
            return await client.post(
                "/semantic-search",
                json={
                    "query": "Pool beacon",
                    "entity_types": ["use_case"],
                    "search_mode": "keyword_only",
                    "include_relationship_expansion": False,
                },
            )

        requests = [asyncio.create_task(request()) for _ in range(5)]
        try:
            assert await asyncio.to_thread(world.gate.started.wait, 10)
            at_gate = world.metrics.snapshot()
            with world.observer.connect() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                db.execute(text("SET LOCAL statement_timeout='5s'"))
                activity = db.execute(
                    text(
                        "SELECT state,EXTRACT(EPOCH FROM (clock_timestamp()-xact_start))*1000 "
                        "FROM pg_stat_activity WHERE application_name LIKE :label"
                    ),
                    {"label": world.application_name},
                ).all()
            world.gate.release.set()
            responses = await asyncio.wait_for(asyncio.gather(*requests), 12)
            summary = world.metrics.summary()
            print(
                "F03_METRICS "
                + json.dumps(
                    {
                        "route": "agent" if agent else "search",
                        "at_work_start": at_gate,
                        "postgres_activity": [list(row) for row in activity],
                        "outcomes": [response.status_code for response in responses],
                        **summary,
                    },
                    default=float,
                )
            )
            assert all(response.status_code == 200 for response in responses)
            assert at_gate["active_checkouts"].get("authentication", 0) == 0
            assert summary["remaining_checkouts"] == 0
            assert summary["remaining_transactions"] == 0
            assert summary["maximum_session_sql_threads"] == 1
        finally:
            world.gate.release.set()
            await asyncio.gather(*requests, return_exceptions=True)


def test_five_searches_release_authentication_before_repository_checkout(
    world: World,
) -> None:
    asyncio.run(concurrent(world, agent=False))


def test_five_agent_reads_release_authentication_before_conversation_checkout(
    world: World,
) -> None:
    asyncio.run(concurrent(world, agent=True))


@pytest.mark.parametrize("outcome", ["success", "failure", "timeout", "disconnect"])
def test_provider_waits_and_inflight_repository_work_drain(
    world: World, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    async def exercise() -> None:
        # Provider and SQL gates expose resource ownership independently of response timing.
        provider_started = asyncio.Barrier(6)
        provider_release = asyncio.Event()
        world.work_gate = Gate()
        embedding = world.app.state.embedding_service
        original = embedding.embed_query

        async def provider(query, **kwargs):
            await provider_started.wait()
            await provider_release.wait()
            if outcome == "failure":
                raise RetrievalError(Code.CONFIGURATION)
            return await original(query, **kwargs)

        monkeypatch.setattr(embedding, "embed_query", provider)
        if outcome == "timeout":
            monkeypatch.setattr(
                factory,
                "configured_settings",
                lambda: RetrievalSettings(stage_timeout_seconds=1, timeout_seconds=2),
            )
        # A real ephemeral HTTP server proves peer disconnect, rather than only cancelling an ASGI test task.
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server = uvicorn.Server(
            uvicorn.Config(
                world.app, lifespan="off", log_level="critical", access_log=False
            )
        )
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        requests = []
        checking = None
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{listener.getsockname()[1]}",
                cookies={SESSION_COOKIE: create_session_token(world.principal)},
            ) as client:
                requests = [
                    asyncio.create_task(
                        client.post(
                            "/semantic-search",
                            json={
                                "query": "Pool beacon",
                                "entity_types": ["use_case"],
                                "search_mode": "hybrid",
                                "include_relationship_expansion": False,
                            },
                        )
                    )
                    for _ in range(5)
                ]
                assert await asyncio.to_thread(world.gate.started.wait, 10)
                assert world.metrics.snapshot()["active_checkouts"] == {}
                world.gate.release.set()
                await asyncio.wait_for(provider_started.wait(), 5)
                assert await asyncio.to_thread(world.work_gate.started.wait, 5)
                during = world.metrics.snapshot()
                assert during["active_checkouts"] == {"repository": 5}
                if outcome == "success":
                    # A sixth independent read legitimately queues behind five live SQL transactions, not auth.
                    repository = MarketplaceRepository(
                        lambda: world.sessions(info={"purpose": "repository"}),
                        RetrievalSettings(),
                    )
                    context = RetrievalContext(principal_id=world.principal)

                    def read_principal() -> int:
                        with repository.sessions() as db:
                            return repository.actor(db, context).id

                    checking = asyncio.create_task(
                        repository.call(read_principal, Code.LOAD)
                    )
                    async with asyncio.timeout(5):
                        while (
                            world.metrics.snapshot()["attempts"].get("repository", 0)
                            < 6
                        ):
                            await asyncio.sleep(0.01)
                    await asyncio.sleep(0.05)
                    assert not checking.done()
                if outcome == "disconnect":
                    for task in requests:
                        task.cancel()
                    results = await asyncio.gather(*requests, return_exceptions=True)
                    assert all(
                        isinstance(result, asyncio.CancelledError) for result in results
                    )
                elif outcome == "timeout":
                    await asyncio.sleep(1.1)
                    assert all(not task.done() for task in requests)
                provider_release.set()
                world.work_gate.release.set()
                if checking is not None:
                    assert await asyncio.wait_for(checking, 5) == world.principal
                if outcome != "disconnect":
                    responses = await asyncio.wait_for(asyncio.gather(*requests), 5)
                    expected = {"success": 200, "failure": 503, "timeout": 504}[outcome]
                    assert [response.status_code for response in responses] == [
                        expected
                    ] * 5
                server.should_exit = True
                await asyncio.wait_for(serving, 10)
                summary = world.metrics.summary()
                print(
                    "F03_LIFECYCLE "
                    + json.dumps(
                        {"outcome": outcome, "during_provider_wait": during, **summary}
                    )
                )
                assert summary["remaining_checkouts"] == 0
                assert summary["remaining_transactions"] == 0
                assert summary["maximum_session_sql_threads"] == 1
                assert not any(failed for _, _, failed in world.metrics.waits)
        finally:
            world.gate.release.set()
            world.work_gate.release.set()
            provider_release.set()
            await asyncio.gather(*requests, return_exceptions=True)
            if checking is not None:
                await asyncio.gather(checking, return_exceptions=True)
            server.should_exit = True
            await asyncio.wait_for(serving, 10)
            listener.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "credential",
    ["valid", "missing", "invalid", "expired", "revoked", "disabled", "header"],
)
@pytest.mark.parametrize("agent", [False, True])
def test_read_authentication_policies_return_connections(
    world: World, credential: str, agent: bool
) -> None:
    with world.sessions(info={"purpose": "control"}) as db, db.begin():
        reader = db.get(User, world.principal)
        assert reader is not None
        if credential == "revoked":
            reader.session_version += 1
        if credential == "disabled":
            reader.is_disabled = True

    async def exercise() -> None:
        world.gate.release.set()
        token = create_session_token(
            world.principal, now=0 if credential == "expired" else None
        )
        cookies = (
            {}
            if credential == "missing"
            else {SESSION_COOKIE: "invalid" if credential == "invalid" else token}
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=world.app),
            base_url="http://test",
            cookies=cookies,
        ) as client:
            response = await client.get(
                f"/agent/conversations/{world.conversation}"
                if agent
                else "/entities/use_case/1/related",
                headers={"Authorization": "Bearer forbidden"}
                if credential == "header"
                else {},
            )
        assert response.status_code == (200 if credential == "valid" else 401)
        assert world.metrics.summary()["remaining_checkouts"] == 0
        assert world.metrics.summary()["remaining_transactions"] == 0

    asyncio.run(exercise())


def test_live_repository_denial_after_authentication(world: World) -> None:
    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=world.app),
            base_url="http://test",
            cookies={SESSION_COOKIE: create_session_token(world.principal)},
        ) as client:
            requests = [
                asyncio.create_task(
                    client.post(
                        "/semantic-search",
                        json={
                            "query": "Pool beacon",
                            "entity_types": ["use_case"],
                            "search_mode": "keyword_only",
                            "include_relationship_expansion": False,
                        },
                    )
                )
                for _ in range(5)
            ]
            try:
                assert await asyncio.to_thread(world.gate.started.wait, 5)
                assert world.metrics.snapshot()["active_checkouts"] == {}
                # A separate committed transaction disables the caller while provider work has not started.
                with Session(world.observer) as db, db.begin():
                    reader = db.get(User, world.principal)
                    assert reader is not None
                    reader.is_disabled = True
                world.gate.release.set()
                responses = await asyncio.wait_for(asyncio.gather(*requests), 5)
                assert [r.status_code for r in responses] == [404] * 5
                assert world.metrics.summary()["remaining_checkouts"] == 0
            finally:
                world.gate.release.set()
                await asyncio.gather(*requests, return_exceptions=True)

    asyncio.run(exercise())


def test_agent_conversation_ownership_survives_plain_context(world: World) -> None:
    with Session(world.observer) as db, db.begin():
        other = User(
            username="other-reader",
            email="other@example.test",
            password="fixture",
            role="guest",
        )
        db.add(other)
        db.flush()
        owner_id = other.id
    foreign = conversations.create(owner_id).id

    async def exercise() -> None:
        world.gate.release.set()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=world.app),
            base_url="http://test",
            cookies={SESSION_COOKIE: create_session_token(world.principal)},
        ) as client:
            response = await client.get(f"/agent/conversations/{foreign}")
        assert response.status_code == 404
        assert response.json() == {"detail": "Conversation not found"}
        assert world.metrics.summary()["remaining_checkouts"] == 0

    asyncio.run(exercise())
