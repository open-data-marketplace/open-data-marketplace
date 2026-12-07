"""Verify conversation continuity and authorization with PostgreSQL persistence."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent import conversations
from app.agent import service as agent_service
from app.agent.model import AgentMessage
from app.agent.tools import AgentContext
from app.core.database.session import engine
from app.data_management_maturity.metric_measurement import (
    SharedMetricRecordPage,
    list_metric_records,
    measure,
)
from app.data_products.model import DataProduct, DataProductUseCase
from app.domains.model import Domain
from app.investigations import cleanup, service
from app.investigations.contracts import InvestigationScope, SelectedEntity
from app.investigations.model import (
    Investigation,
    InvestigationEvidence,
    InvestigationFindingSet,
)
from app.use_cases.model import UseCase
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)

METRIC = "data_product.registered_reuse_pct"


@dataclass
class World:
    """Keep checked identities inside one rollback-only catalogue fixture."""

    sessions: sessionmaker[Session]
    owner: int
    other: int
    domain: int
    products: list[int]
    conversation: str

    def page(self):
        # Read the actual published reuse population using the registered metric.
        with self.sessions() as db:
            actor = db.get(User, self.owner)
            assert actor is not None
            return list_metric_records(
                db, actor, METRIC, domain_ids=[self.domain], limit=2
            )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    # Service commits remain visible across sessions without escaping this test transaction.
    with engine.connect() as connection, connection.begin() as transaction:
        # Metric pages and their supporting conversation reads share one consistent snapshot.
        connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        sessions = sessionmaker(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        for module in (service, conversations, cleanup):
            monkeypatch.setattr(module, "SessionLocal", sessions)
        with sessions() as db, db.begin():
            prefix = uuid4().hex
            users = [
                User(
                    username=f"{prefix}-{i}",
                    password="unused",
                    email=f"{i}@example.test",
                    role="admin",
                )
                for i in range(2)
            ]
            db.add_all(users)
            db.flush()
            domains = [
                Domain(
                    name=f"{prefix}-{i}",
                    description="",
                    functional_owner_id=users[0].id,
                )
                for i in range(2)
            ]
            db.add_all(domains)
            db.flush()
            cases = [
                UseCase(
                    name=f"Case {i}",
                    description="",
                    business_objective="",
                    type="offensive",
                    use_case_owner_id=users[0].id,
                    domain_id=domains[0].id,
                    status="retired" if i == 2 else "active",
                )
                for i in range(3)
            ]
            products = [
                DataProduct(
                    name=f"{prefix}-Product {i // 2}",
                    definition="Synthetic governed Product for registered reuse evidence.",
                    type="subject-oriented",
                    update_frequency="daily",
                    data_product_owner_id=users[0].id,
                    domain_id=domains[i == 6].id,
                    certification_status=False,
                    status="design",
                )
                for i in range(9)
            ]
            db.add_all([*cases, *products])
            db.flush()
            for index, product in enumerate(products):
                if index != 7:
                    publish_fixture(db, product, actor=users[0])
            # A design-stage Product and a Product with only one active consumer must never qualify.
            for i, product in enumerate(products):
                for case in cases[:2] if i != 8 else cases[1:]:
                    db.add(
                        DataProductUseCase(
                            data_product_id=product.id, use_case_id=case.id
                        )
                    )
            owner, other = users[0].id, users[1].id
            domain, ids = domains[0].id, [p.id for p in products[:6]]
        conversation = conversations.create(owner).id
        service.load_or_create(
            "general", conversation, owner, InvestigationScope(domain_ids=[domain])
        )
        yield World(sessions, owner, other, domain, ids, conversation)
        transaction.rollback()


def rejected(status: int, call, *args, **kwargs) -> None:
    # Check deliberate public status codes, including indistinguishable foreign identities.
    with pytest.raises(HTTPException) as error:
        call(*args, **kwargs)
    assert error.value.status_code == status


def test_conversations_are_owner_scoped(world: World):
    """Even administrators cannot read another person's conversation."""
    rejected(404, conversations.read, world.conversation, world.other)
    rejected(404, service.load_or_create, "general", world.conversation, world.other)


def test_receipts_and_continuations_are_bound_to_owner_and_conversation(world: World):
    """A valid receipt or cursor cannot be replayed under another investigation."""
    receipt, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    assert cursor is not None
    other_conversation = conversations.create(world.owner).id
    service.load_or_create("general", other_conversation, world.owner)
    rejected(404, service.evidence, "general", other_conversation, receipt, world.owner)
    rejected(404, service.evidence, "general", world.conversation, receipt, world.other)
    rejected(
        404,
        service.continue_records,
        other_conversation,
        cursor,
        world.owner,
        "general",
    )
    rejected(
        404,
        service.continue_records,
        world.conversation,
        cursor,
        world.other,
        "general",
    )
    assert (
        service.evidence(
            "general", world.conversation, receipt, world.owner
        ).evidence_id
        == receipt
    )


def test_live_pagination_preserves_scope_filters_order_and_ids(world: World):
    """Direct continuation reproduces the checked query without a provider call."""
    first = world.page()
    assert first.total == 6
    assert [r.entity_id for r in first.records] == world.products[:2]
    _, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, first
    )
    assert cursor is not None
    second = service.continue_records(
        world.conversation, cursor, world.owner, "general"
    )
    third = service.continue_records(world.conversation, cursor, world.owner, "general")
    assert isinstance(second.page, SharedMetricRecordPage)
    assert isinstance(third.page, SharedMetricRecordPage)
    assert [r.entity_id for r in second.page.records] == world.products[2:4]
    assert [r.entity_id for r in third.page.records] == world.products[4:]
    assert third.continuation_ref is None
    for page in (first, second.page, third.page):
        assert page.requested_domain_ids == [world.domain]
        assert page.resolved_domain_ids == [world.domain]
        assert page.include_enterprise_shared is False
        assert page.include_unassigned is False
        assert page.metric_id == METRIC
    with world.sessions() as db:
        finding = db.get(InvestigationFindingSet, cursor)
        assert finding is not None and finding.next_page == 4


def test_stale_revisions_and_scope_switch_clear_active_selections(world: World):
    """Scope changes clear incompatible referents and stale clients cannot overwrite them."""
    receipt, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    service.select_from_evidence(
        world.conversation, world.owner, receipt, world.products[0]
    )
    current = service.read_context("general", world.conversation, world.owner)
    assert current.context.active_finding_set == cursor
    assert current.context.selected_entity == SelectedEntity(
        entity_type="data_product", entity_id=world.products[0]
    )
    scope = InvestigationScope(
        domain_ids=None, include_enterprise_shared=True, include_unassigned=True
    )
    updated, revision = service.switch_scope(
        "general", world.conversation, world.owner, current.revision, scope
    )
    assert updated.selected_entity is None and updated.active_finding_set is None
    assert updated.continuation_state == {} and updated.evidence_refs == [receipt]
    rejected(
        409,
        service.switch_scope,
        "general",
        world.conversation,
        world.owner,
        current.revision,
        scope,
    )
    restored = service.read_context("general", world.conversation, world.owner)
    assert (
        restored.revision == revision
        and service.effective_scope(restored.context) == scope
    )


def saved_answer(world: World, receipt: str) -> str:
    # Persist both linked and legacy metric answers so restore uses real stored turns.
    with world.sessions() as db, db.begin():
        actor = db.get(User, world.owner)
        assert actor is not None
        answer = service.metric_summary(
            measure(db, actor, METRIC, domain_ids=[world.domain])
        )
        for position, refs in enumerate(([receipt], []), start=1):
            db.add(
                AgentMessage(
                    id=str(uuid4()),
                    conversation_id=world.conversation,
                    request_id=str(uuid4()),
                    position=position,
                    prompt="Measure reuse",
                    answer=answer,
                    status="completed",
                    sources=[],
                    evidence_refs=refs,
                    degraded=False,
                    expires_at=service.expiry(),
                )
            )
        return answer


def restored_answers(world: World):
    # Reauthorize database receipts through the production restore path, without model generation.
    state = cast(
        AgentContext,
        SimpleNamespace(principal=SimpleNamespace(principal_id=world.owner)),
    )
    return asyncio.run(
        agent_service.authorized_history(
            conversations.read(world.conversation, world.owner), state
        )
    ).turns


def test_revocation_blocks_evidence_saved_answers_and_continuation(world: World):
    """Persisted evidence never preserves a permission that its owner has lost."""
    receipt, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    original = saved_answer(world, receipt)
    assert restored_answers(world)[0].answer == original
    assert "Please ask again" in restored_answers(world)[1].answer
    with world.sessions() as db, db.begin():
        actor = db.get(User, world.owner)
        assert actor is not None
        actor.role = "guest"
    rejected(403, service.evidence, "general", world.conversation, receipt, world.owner)
    rejected(
        403,
        service.continue_records,
        world.conversation,
        cursor,
        world.owner,
        "general",
    )
    assert all("Please ask again" in turn.answer for turn in restored_answers(world))


def test_expired_evidence_and_unlinked_metric_answers_require_refresh(world: World):
    """Neither old unlinked numeric prose nor an expired receipt can be restored as current."""
    receipt, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    saved_answer(world, receipt)
    with world.sessions() as db, db.begin():
        evidence = db.get(InvestigationEvidence, receipt)
        finding = db.get(InvestigationFindingSet, cursor)
        assert evidence is not None and finding is not None
        evidence.expires_at = finding.expires_at = service.now() - timedelta(hours=1)
    rejected(410, service.evidence, "general", world.conversation, receipt, world.owner)
    rejected(
        410,
        service.continue_records,
        world.conversation,
        cursor,
        world.owner,
        "general",
    )
    assert all("Please ask again" in turn.answer for turn in restored_answers(world))


def test_cleanup_respects_live_children_foreign_keys_and_repeatability(world: World):
    """Small cleanup passes leave a parent alive until every child is eligible for removal."""
    receipt, cursor = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    past = service.now() - timedelta(hours=1)
    with world.sessions() as db, db.begin():
        row = db.scalar(
            select(Investigation).where(
                Investigation.conversation_id == world.conversation
            )
        )
        finding = db.get(InvestigationFindingSet, cursor)
        assert row is not None and finding is not None
        row.expires_at = finding.expires_at = past
    assert cleanup.purge_expired(1) == {
        "evidence": 0,
        "finding_sets": 1,
        "investigations": 0,
    }
    assert (
        service.evidence(
            "general", world.conversation, receipt, world.owner
        ).evidence_id
        == receipt
    )
    with world.sessions() as db, db.begin():
        evidence = db.get(InvestigationEvidence, receipt)
        assert evidence is not None
        evidence.expires_at = past
    assert cleanup.purge_expired(1) == {
        "evidence": 1,
        "finding_sets": 0,
        "investigations": 1,
    }
    assert cleanup.purge_expired(1) == {
        "evidence": 0,
        "finding_sets": 0,
        "investigations": 0,
    }
    assert conversations.read(world.conversation, world.owner).id == world.conversation


def test_unlinked_freeform_metric_ratio_is_redacted_on_reload(world: World):
    """Older provider prose cannot preserve an unchecked aggregate just by using a different opening."""
    receipt, _ = service.capture_shared_metric_records(
        world.conversation, world.owner, world.page()
    )
    saved_answer(world, receipt)
    with world.sessions() as db, db.begin():
        legacy = db.scalar(
            select(AgentMessage).where(
                AgentMessage.conversation_id == world.conversation,
                AgentMessage.position == 2,
            )
        )
        assert legacy is not None
        legacy.answer = "For Customer, data_product.registered_reuse_pct is 1 of 1 eligible published Products, 100.0%."
    assert "Please ask again" in restored_answers(world)[1].answer
