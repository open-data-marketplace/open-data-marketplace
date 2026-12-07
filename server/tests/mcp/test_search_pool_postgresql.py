"""Independent MCP discovery must not reserve authentication connections."""

import asyncio
import json
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, get_ident
from time import perf_counter
from types import SimpleNamespace

import anyio
import pytest
from fastapi import HTTPException
from fastmcp.exceptions import ToolError
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request

from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation, ExternalAgent, ExternalAgentToken
from app.external_agents.service import issue_credential
from app.mcp import audit, marketplace_search, service, tools
from app.semantic_index.retrieval.fakes import SyntheticEmbedding, SyntheticVectorStore
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.use_cases.model import UseCase
from app.users.model import User
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)
purpose = ContextVar("mcp_search_checkout_purpose", default="other")


@dataclass
class Checkouts:
    # Measure real first-checkout waits and transaction lifetimes, rather than counting Session objects.
    active: dict[int, str] = field(default_factory=dict)
    waits: list[tuple[str, float, bool]] = field(default_factory=list)
    transactions: dict[int, tuple[str, float]] = field(default_factory=dict)
    lifetimes: list[tuple[str, float]] = field(default_factory=list)
    threads: dict[Session, set[int]] = field(default_factory=dict)
    peak: int = 0
    lock: Lock = field(default_factory=Lock)

    def snapshot(self):
        # Snapshot only fixture instrumentation, never cookies or bearer credentials.
        with self.lock:
            return {
                "active": list(self.active.values()),
                "peak": self.peak,
                "waits_ms": list(self.waits),
                "transaction_ms": list(self.lifetimes),
                "active_transactions": len(self.transactions),
                "transaction_ages_ms": [
                    [role, (perf_counter() - start) * 1000]
                    for role, start in self.transactions.values()
                ],
                "maximum_session_threads": max(
                    (len(threads) for threads in self.threads.values()), default=0
                ),
            }


@pytest.fixture
def world(monkeypatch):
    # All authentication, independent retrieval and receipt writes share exactly two physical connections.
    with isolated_catalogue("_mcp_search_pool_test") as (catalogue, _):
        bounded = create_engine(
            catalogue.url, pool_size=2, max_overflow=0, pool_timeout=0.4
        )
        metrics = Checkouts()

        class ObservedSession(Session):
            def connection(self, *args, **kwargs):
                # Attribute first SQL acquisition even when pool admission fails before transaction begin.
                if self.info.get("measured"):
                    return super().connection(*args, **kwargs)
                self.info["measured"] = True
                role = self.info.get("purpose", "other")
                token = purpose.set(role)
                start, failed = perf_counter(), False
                try:
                    return super().connection(*args, **kwargs)
                except Exception:
                    failed = True
                    raise
                finally:
                    purpose.reset(token)
                    with metrics.lock:
                        metrics.waits.append(
                            (role, (perf_counter() - start) * 1000, failed)
                        )

        sessions = sessionmaker(
            bounded, class_=ObservedSession, expire_on_commit=False, autoflush=False
        )
        with sessions.begin() as db:
            human = User(
                username="m02-human",
                email="reader@example.test",
                password="unused",
                role="guest",
            )
            db.add(human)
            db.flush()
            domain = Domain(
                name="M02 domain", description="", functional_owner_id=human.id
            )
            db.add(domain)
            db.flush()
            agent = ExternalAgent(
                name="M02 agent",
                description="Pool regression",
                domain_id=domain.id,
                domain_role="reader",
                enabled=True,
                permissions=["data_management_search"],
                created_by_id=human.id,
            )
            db.add(agent)
            db.flush()
            credential, secret = issue_credential(db, human, agent, None)
            item = UseCase(
                name="M02 beacon",
                description="Bounded discovery",
                business_objective="",
                type="offensive",
                use_case_owner_id=human.id,
                domain_id=domain.id,
                status="active",
            )
            db.add(item)
            db.flush()
            human_id, agent_id, token_id, item_id = (
                human.id,
                agent.id,
                credential.id,
                item.id,
            )

        @event.listens_for(ObservedSession, "do_orm_execute")
        def acquire(state):
            # SQL on one Session must stay on the worker that owns that transaction.
            with metrics.lock:
                metrics.threads.setdefault(state.session, set()).add(get_ident())
            state.session.connection()

        @event.listens_for(bounded, "checkout")
        def checkout(_connection, record, _proxy):
            with metrics.lock:
                metrics.active[id(record)] = purpose.get()
                metrics.peak = max(metrics.peak, len(metrics.active))

        @event.listens_for(bounded, "checkin")
        def checkin(_connection, record):
            with metrics.lock:
                metrics.active.pop(id(record))

        @event.listens_for(ObservedSession, "after_begin")
        def begin(_session, transaction, _connection):
            with metrics.lock:
                metrics.transactions[id(transaction)] = (
                    _session.info.get("purpose", "other"),
                    perf_counter(),
                )

        @event.listens_for(ObservedSession, "after_transaction_end")
        def end(_session, transaction):
            with metrics.lock:
                recorded = metrics.transactions.pop(id(transaction), None)
                if recorded is not None:
                    role, start = recorded
                    metrics.lifetimes.append((role, (perf_counter() - start) * 1000))

        monkeypatch.setattr(
            service,
            "SessionLocal",
            lambda: sessions(info={"purpose": "authentication"}),
        )
        monkeypatch.setattr(
            marketplace_search,
            "SessionLocal",
            lambda: sessions(info={"purpose": "retrieval"}),
        )
        monkeypatch.setattr(
            audit, "SessionLocal", lambda: sessions(info={"purpose": "receipt"})
        )
        tool = asyncio.run(tools.mcp.get_tools())["data_management_search"]

        def request(kind):
            # Exercise real signed human cookies and issued digest-backed agent credentials.
            headers = (
                [
                    (
                        b"cookie",
                        f"{SESSION_COOKIE}={create_session_token(human_id)}".encode(),
                    )
                ]
                if kind == "human"
                else [(b"authorization", f"Bearer {secret}".encode())]
            )
            return Request(
                {
                    "type": "http",
                    "headers": headers,
                    "app": SimpleNamespace(state=SimpleNamespace()),
                }
            )

        yield SimpleNamespace(
            engine=bounded,
            sessions=sessions,
            metrics=metrics,
            tool=tool,
            request=request,
            human_id=human_id,
            agent_id=agent_id,
            token_id=token_id,
            item_id=item_id,
        )
        assert not metrics.active and not metrics.transactions
        bounded.dispose()


@pytest.mark.parametrize("kind", ["human", "agent"])
@pytest.mark.parametrize("backend", ["fallback", "hybrid"])
def test_two_searches_release_authentication_before_independent_reads(
    world, monkeypatch, kind, backend
):
    # Both invocations finish real authentication before either starts borrowing retrieval connections.
    original = marketplace_search.search
    snapshots = []
    provider_snapshots = []
    embedding = SyntheticEmbedding()
    store = SyntheticVectorStore(specification_from_embedding(embedding.info, "m02"))
    embed = embedding.embed_query

    async def provider(*args, **kwargs):
        provider_snapshots.append(world.metrics.snapshot())
        return await embed(*args, **kwargs)

    monkeypatch.setattr(embedding, "embed_query", provider)

    async def scenario():
        barrier = asyncio.Barrier(2)

        async def admitted(*args):
            await barrier.wait()
            assert isinstance(args[1], (int, AgentPrincipal))
            snapshots.append(world.metrics.snapshot())
            return await original(*args)

        monkeypatch.setattr(marketplace_search, "search", admitted)
        data = marketplace_search.SearchMarketplaceInput(
            query="M02 beacon", entity_types=["use_case"]
        )
        requests = [world.request(kind) for _ in range(2)]
        if backend == "hybrid":
            for request in requests:
                request.app.state.embedding_service = embedding
                request.app.state.semantic_vector_store = store
        return await asyncio.gather(
            *(world.tool.fn(data, request) for request in requests),
            return_exceptions=True,
        )

    outcomes = asyncio.run(scenario())
    report = {
        "admission": snapshots,
        "provider_admission": provider_snapshots,
        "outcomes": [type(result).__name__ for result in outcomes],
        "drained": world.metrics.snapshot(),
    }
    folder = Path(__file__).resolve().parents[3] / "test-results/m02-auth-pool"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"after-{kind}-{backend}.json").write_text(json.dumps(report, indent=2))
    assert all("authentication" not in snapshot["active"] for snapshot in snapshots)
    for result in outcomes:
        assert isinstance(result, marketplace_search.SearchMarketplaceResponse), report
        assert [item.id for item in result.results] == [world.item_id]
        assert result.degraded == (backend == "fallback")
        if backend == "fallback":
            assert result.warnings == [
                "semantic_search_unavailable_keyword_results_only"
            ]
    assert all(
        "authentication" not in snapshot["active"] for snapshot in provider_snapshots
    )
    assert bool(provider_snapshots) == (backend == "hybrid")
    assert world.engine.pool.checkedout() == 0
    assert world.metrics.snapshot()["maximum_session_threads"] == 1
    with world.sessions() as db:
        receipts = list(db.scalars(select(AgentInvocation)))
        assert len(receipts) == 2
        assert all(
            row.outcome == "succeeded" and row.status_code == 200 for row in receipts
        )
        assert all(
            row.caller_kind == ("user" if kind == "human" else "agent")
            for row in receipts
        )
        assert all(
            row.username == "m02-human" and row.agent_id is None
            if kind == "human"
            else row.agent_id == world.agent_id
            and row.credential_id == world.token_id
            and row.username is None
            for row in receipts
        )
        assert len({row.correlation_id for row in receipts}) == 2


@pytest.mark.parametrize("kind", ["human", "agent"])
@pytest.mark.parametrize("status", [403, 500])
def test_inner_failure_keeps_receipt_and_releases_owned_sessions(
    world, monkeypatch, kind, status
):
    # Downstream denials and unexpected failures keep their existing distinct receipt outcomes.
    def failed(*_args):
        with world.sessions(info={"purpose": "retrieval"}) as db:
            db.scalar(select(User.id))
            if status == 403:
                raise HTTPException(403, "Denied by authoritative read")
            raise RuntimeError("private diagnostic")

    monkeypatch.setattr(marketplace_search, "keyword_candidates", failed)
    data = marketplace_search.SearchMarketplaceInput(
        query="M02", entity_types=["use_case"]
    )
    with pytest.raises(ToolError) as caught:
        asyncio.run(world.tool.fn(data, world.request(kind)))
    assert "private diagnostic" not in str(caught.value)
    assert not world.metrics.active
    with world.sessions() as db:
        receipt = db.scalars(select(AgentInvocation)).one()
        assert receipt.status_code == status
        assert receipt.outcome == ("denied" if status == 403 else "failed")
        assert receipt.username == ("m02-human" if kind == "human" else None)
        assert receipt.agent_id == (world.agent_id if kind == "agent" else None)


@pytest.mark.parametrize(
    "kind,denial",
    [
        ("human", "invalid"),
        ("human", "revoked"),
        ("human", "disabled"),
        ("human", "bad_bearer"),
        ("agent", "invalid"),
        ("agent", "revoked"),
        ("agent", "expired"),
        ("agent", "disabled"),
        ("agent", "grant"),
    ],
)
def test_real_credential_and_grant_denials_fail_closed(
    world, monkeypatch, kind, denial
):
    # Failed credential resolution has no verified invocation identity; denied grants do.
    request = world.request(kind)
    with world.sessions.begin() as db:
        if denial == "revoked":
            if kind == "human":
                db.get_one(User, world.human_id).session_version += 1
            else:
                db.get_one(
                    ExternalAgentToken, world.token_id
                ).revoked_at = datetime.now(UTC).replace(tzinfo=None)
        elif denial == "expired":
            db.get_one(ExternalAgentToken, world.token_id).expires_at = datetime.now(
                UTC
            ).replace(tzinfo=None) - timedelta(seconds=1)
        elif denial == "disabled":
            if kind == "human":
                db.get_one(User, world.human_id).is_disabled = True
            else:
                db.get_one(ExternalAgent, world.agent_id).enabled = False
        elif denial == "grant":
            db.get_one(ExternalAgent, world.agent_id).permissions = []
    if denial == "invalid":
        name, value = (
            (b"cookie", f"{SESSION_COOKIE}=invalid".encode())
            if kind == "human"
            else (b"authorization", b"Bearer invalid")
        )
        request = Request({**request.scope, "headers": [(name, value)]})
    elif denial == "bad_bearer":
        request = Request(
            {
                **request.scope,
                "headers": [
                    *request.scope["headers"],
                    (b"authorization", b"Bearer invalid"),
                ],
            }
        )

    async def forbidden(*_args):
        pytest.fail("A denied caller reached retrieval")

    monkeypatch.setattr(marketplace_search, "search", forbidden)
    data = marketplace_search.SearchMarketplaceInput(query="M02")
    with pytest.raises(ToolError):
        asyncio.run(world.tool.fn(data, request))
    assert not world.metrics.active
    with world.sessions() as db:
        receipts = list(db.scalars(select(AgentInvocation)))
        assert len(receipts) == (1 if denial == "grant" else 0)
        if receipts:
            assert receipts[0].status_code == 403 and receipts[0].outcome == "denied"
            assert receipts[0].agent_id == world.agent_id


@pytest.mark.parametrize("kind", ["human", "agent"])
@pytest.mark.parametrize("cancellation", ["task", "scope"])
def test_cancellation_drains_inner_work_and_records_failure(
    world, monkeypatch, kind, cancellation
):
    # Cancel while SQL work owns a connection; releasing its gate must return all checkouts.
    started, release, finished = Event(), Event(), Event()
    original = marketplace_search.keyword_candidates

    def paused(*args):
        try:
            rows = original(*args)
            with world.sessions(info={"purpose": "retrieval"}) as db:
                db.scalar(select(User.id))
                started.set()
                if not release.wait(5):
                    raise TimeoutError("Test did not release its SQL gate")
            return rows
        finally:
            finished.set()

    monkeypatch.setattr(marketplace_search, "keyword_candidates", paused)

    async def scenario():
        data = marketplace_search.SearchMarketplaceInput(
            query="M02", entity_types=["use_case"]
        )
        if cancellation == "scope":
            async with anyio.create_task_group() as group:
                group.start_soon(world.tool.fn, data, world.request(kind))
                try:
                    assert await asyncio.to_thread(started.wait, 5)
                    assert list(world.metrics.active.values()) == ["retrieval"]
                finally:
                    group.cancel_scope.cancel()
                    release.set()
            assert await asyncio.to_thread(finished.wait, 5)
            return
        task = asyncio.create_task(world.tool.fn(data, world.request(kind)))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            assert list(world.metrics.active.values()) == ["retrieval"]
            task.cancel()
            await asyncio.sleep(0)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(finished.wait, 5)

    asyncio.run(scenario())
    assert not world.metrics.active
    with world.sessions() as db:
        receipt = db.scalars(select(AgentInvocation)).one()
        assert receipt.status_code == 500 and receipt.outcome == "failed"
        assert receipt.caller_kind == ("user" if kind == "human" else "agent")


def test_human_disabled_after_admission_is_rechecked_in_owned_read(world, monkeypatch):
    # A plain identity cannot bypass the current account gate when the authoritative read starts.
    original = marketplace_search.search

    async def disabled(*args):
        def update():
            with world.sessions.begin() as db:
                db.get_one(User, world.human_id).is_disabled = True

        await asyncio.to_thread(update)
        return await original(*args)

    monkeypatch.setattr(marketplace_search, "search", disabled)
    data = marketplace_search.SearchMarketplaceInput(
        query="M02", entity_types=["use_case"]
    )
    with pytest.raises(ToolError):
        asyncio.run(world.tool.fn(data, world.request("human")))
    assert not world.metrics.active
    with world.sessions() as db:
        receipt = db.scalars(select(AgentInvocation)).one()
        assert receipt.outcome == "denied" and receipt.status_code == 401


@pytest.mark.parametrize("kind", ["human", "agent"])
def test_read_receipt_keeps_initiating_identity(world, monkeypatch, kind):
    # Revalidation may see renamed profiles, but the invocation remains attributed to its initiating identity.
    original = marketplace_search.search

    async def renamed(*args):
        def update():
            with world.sessions.begin() as db:
                if kind == "human":
                    user = db.get_one(User, world.human_id)
                    user.username, user.email = "renamed", "changed@example.test"
                else:
                    db.get_one(ExternalAgent, world.agent_id).name = "renamed"

        await asyncio.to_thread(update)
        return await original(*args)

    monkeypatch.setattr(marketplace_search, "search", renamed)
    data = marketplace_search.SearchMarketplaceInput(
        query="M02", entity_types=["use_case"]
    )
    assert asyncio.run(world.tool.fn(data, world.request(kind))).results
    with world.sessions() as db:
        receipt = db.scalars(select(AgentInvocation)).one()
        if kind == "human":
            assert (
                receipt.username == "m02-human"
                and receipt.email == "reader@example.test"
            )
        else:
            assert receipt.agent_name == "M02 agent"
            assert (
                receipt.agent_id == world.agent_id
                and receipt.credential_id == world.token_id
            )


def test_missing_required_receipt_never_returns_success(world, monkeypatch):
    # A successful read with failed durable receipt persistence must remain an explicit MCP failure.
    @event.listens_for(Session, "before_flush")
    def unavailable(db, _context, _instances):
        if any(isinstance(row, AgentInvocation) for row in db.new):
            raise RuntimeError("receipt unavailable")

    try:
        data = marketplace_search.SearchMarketplaceInput(
            query="M02", entity_types=["use_case"]
        )
        with pytest.raises(ToolError):
            asyncio.run(world.tool.fn(data, world.request("human")))
        assert not world.metrics.active
    finally:
        event.remove(Session, "before_flush", unavailable)
