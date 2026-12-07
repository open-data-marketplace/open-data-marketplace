"""Rollback-only issue receipt integration on a migrated, isolated PostgreSQL database."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import inspect, update
from sqlalchemy.orm import sessionmaker

from app.agent import conversations, tools
from app.agent import service as agent_service
from app.agent.schemas import ChatRequest, IssueSourceProvenance
from app.core.database.session import engine
from app.data_issues import service as issue_service
from app.data_issues.model import DataIssue, DataIssueSubject
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.investigations import service
from app.investigations.model import InvestigationEvidence
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.users.model import User
from tests.agent.test_agent import state

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)


@pytest.fixture
def issue_world(monkeypatch):
    """Refuse stale infrastructure before writing; every service commit stays in a savepoint."""
    inspector = inspect(engine)
    if not inspector.has_table("assistant_investigation_evidence"):
        pytest.skip("isolated PostgreSQL lacks investigation migrations")
    columns = {column["name"] for column in inspector.get_columns("data_issue")}
    missing = set(DataIssue.__table__.columns.keys()) - columns
    if missing:
        pytest.skip(
            "isolated PostgreSQL lacks Data Issue columns: "
            + ", ".join(sorted(missing))
        )
    with engine.connect() as connection, connection.begin() as transaction:
        sessions = sessionmaker(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        for module in (conversations, service, tools):
            monkeypatch.setattr(module, "SessionLocal", sessions)
        with sessions() as db, db.begin():
            prefix = uuid4().hex
            people = [
                User(
                    username=f"{prefix}-{i}",
                    password="unused",
                    email=f"{prefix}-{i}@example.test",
                    role="guest",
                )
                for i in range(2)
            ]
            db.add_all(people)
            db.flush()
            domains = [
                Domain(
                    name=f"{prefix}-{i}",
                    description="Synthetic",
                    functional_owner_id=people[1].id,
                )
                for i in range(2)
            ]
            db.add_all(domains)
            db.flush()
            issue = DataIssue(
                title="Synthetic issue",
                description="Checked issue facts",
                status="IN_PROGRESS",
                severity="critical",
                priority="high",
                origin="MANUAL",
                data_domain_id=domains[1].id,
                reporter_id=people[0].id,
            )
            db.add(issue)
            db.flush()
            owner, other, issue_id = people[0].id, people[1].id, issue.id
            root_domain, issue_domain = domains[0].id, domains[1].id
        conversation = conversations.create(owner).id
        service.load_or_create("general", conversation, owner)
        with sessions() as db:
            actor = db.get(User, owner)
            assert actor is not None
            current = issue_service.read_issue(db, actor, issue_id)
        reference = service.capture_issue(conversation, owner, current)
        receipt = service.evidence("general", conversation, reference, owner)
        source = tools.issue_source(current).model_copy(
            update={
                "provenance": IssueSourceProvenance(
                    evidence_id=reference,
                    observed_at=receipt.observed_at,
                    expires_at=receipt.expires_at,
                    resource_version=current.version,
                    updated_at=current.updated_at,
                )
            }
        )
        turn = conversations.begin(
            conversation,
            owner,
            ChatRequest(message=f"Show issue {issue_id}", request_id=uuid4()),
            state().settings,
        )
        conversations.finish(
            conversation,
            owner,
            turn.id,
            f"Issue is IN_PROGRESS [data_issue:{issue_id}].",
            [source],
            False,
            "completed",
            [reference],
        )
        yield SimpleNamespace(
            sessions=sessions,
            owner=owner,
            other=other,
            issue=issue_id,
            domain=issue_domain,
            root_domain=root_domain,
            conversation=conversation,
            reference=reference,
        )
        transaction.rollback()


def test_real_issue_receipt_cross_domain_access_and_revocation(issue_world):
    """Issue participation, not an unrelated catalogue Domain filter, authorizes access."""
    world = issue_world
    principal = RetrievalContext(
        principal_id=world.owner, authorized_domain_ids=frozenset({world.root_domain})
    )
    sources = tools.load_sources([("data_issue", world.issue)], principal)
    assert sources[0].domain is not None
    assert sources[0].domain.id == world.domain
    with pytest.raises(HTTPException) as foreign:
        service.evidence("general", world.conversation, world.reference, world.other)
    assert foreign.value.status_code == 404
    with world.sessions() as db, db.begin():
        db.execute(
            update(DataIssue)
            .where(DataIssue.id == world.issue)
            .values(reporter_id=None)
        )
    with pytest.raises(HTTPException) as revoked:
        service.evidence("general", world.conversation, world.reference, world.owner)
    assert (
        revoked.value.status_code == 404
        and revoked.value.detail == "Evidence not found"
    )
    context = state()
    context.principal = principal
    restored = asyncio.run(
        agent_service.authorized_history(
            conversations.read(world.conversation, world.owner), context
        )
    )
    assert restored.turns[0].sources == []
    assert "IN_PROGRESS" not in restored.turns[0].answer


def test_real_private_subject_invalidates_receipt(issue_world):
    """A new private subject hides the entire issue despite continued reporter participation."""
    world = issue_world
    with world.sessions() as db, db.begin():
        glossary = Glossary(
            name=uuid4().hex,
            description="Private",
            domain_id=world.domain,
            glossary_owner_id=world.other,
            status="private",
        )
        db.add(glossary)
        db.flush()
        db.add(
            DataIssueSubject(
                issue_id=world.issue, glossary_id=glossary.id, role="AFFECTED"
            )
        )
    with pytest.raises(HTTPException) as hidden:
        service.evidence("general", world.conversation, world.reference, world.owner)
    assert hidden.value.status_code == 404
    assert hidden.value.detail == "Evidence not found"


def test_real_expired_receipt_cannot_replay_saved_issue(issue_world):
    """Time-based expiry is checked even while resource visibility is unchanged."""
    world = issue_world
    with world.sessions() as db, db.begin():
        db.execute(
            update(InvestigationEvidence)
            .where(InvestigationEvidence.id == world.reference)
            .values(expires_at=service.now() - timedelta(seconds=1))
        )
    with pytest.raises(HTTPException) as expired:
        service.evidence("general", world.conversation, world.reference, world.owner)
    assert expired.value.status_code == 410
