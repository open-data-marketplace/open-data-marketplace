"""Exercise durable demo audit receipts in rollback-isolated PostgreSQL transactions."""

from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, date
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.audit.events import AuditEvent, AuditSubject
from app.audit.explorer import search_records
from app.audit.explorer_schemas import AuditSearch
from app.audit.model import AuditRecord, AuditRecordSubject
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.external_agents.model import ExternalAgentToken, ExternalClient
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from scripts import seed_audit_explorer as audit

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> Generator[Session, None, None]:
    """Keep seed commits inside a rollback and enforce the real audit attribution guard."""
    suffix = uuid4().hex[:10]
    monkeypatch.setattr(
        audit, "DOMAINS", (replace(audit.DOMAINS[0], name=f"Audit seed {suffix}"),)
    )
    monkeypatch.setattr(audit, "SEED_PREFIX", f"demo-audit-explorer-test-{suffix}")
    monkeypatch.setattr(audit, "CLIENT_NAME_PREFIX", f"Demo Audit Explorer {suffix}")
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
            info={"audit_strict": True},
        ) as session,
    ):
        try:
            yield session
        finally:
            transaction.rollback()


def prerequisites(
    db: Session,
) -> tuple[User, BusinessTerm, DataProduct, DataUseContract, UseCase]:
    """Build the smallest real catalogue supporting the four linked demo scenarios."""
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        user = User(
            username=f"demo.audit.{uuid4().hex}",
            email=f"{uuid4().hex}@example.test",
            password="unused",
            role="admin",
        )
        db.add(user)
        db.flush()
        domain = Domain(
            name=audit.DOMAINS[0].name, description="Demo", functional_owner_id=user.id
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Demo glossary",
            description="Demo",
            domain_id=domain.id,
            glossary_owner_id=user.id,
        )
        use_case = UseCase(
            name="Demo retention",
            description="Demo",
            business_objective="Demo",
            type="defensive",
            domain_id=domain.id,
            use_case_owner_id=user.id,
        )
        product = DataProduct(
            name="Demo customer product",
            definition="Demo",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=user.id,
            domain_id=domain.id,
            certification_status=False,
        )
        db.add_all([glossary, use_case, product])
        db.flush()
        term = BusinessTerm(
            name="Demo customer term",
            definition="Demo",
            glossary_id=glossary.id,
            business_term_owner_id=user.id,
        )
        contract = DataUseContract(
            use_case_activity=UseCaseActivity(
                use_case=use_case,
                name="Test activity",
                description="Use data in this scenario",
            ),
            purpose="Demo",
            justification="Demo",
            start_date=date(2026, 1, 1),
            requested_by_user_id=user.id,
        )
        db.add_all([term, contract])
        db.flush()
        db.add(
            DataUseContractDataProduct(
                data_use_contract_id=contract.id,
                data_product_id=product.id,
                data_product_owner_id=user.id,
            )
        )
    return user, term, product, contract, use_case


def demo_records(db: Session) -> list[AuditRecord]:
    """Select only this phase's receipts, excluding normal catalogue setup audit records."""
    return list(
        db.scalars(
            select(AuditRecord)
            .where(AuditRecord.correlation_id == audit.SEED_PREFIX)
            .order_by(AuditRecord.id)
        )
    )


def test_seed_is_searchable_linked_and_repeatable_without_catalogue_changes(
    db: Session,
) -> None:
    """The common demo examples enrich investigations, not actual product or contract state."""
    user, term, product, contract, use_case = prerequisites(db)
    assert audit.seed(db) == audit.SeedResult(created=32, preserved=0)
    with db.begin():
        records = demo_records(db)
        original = [
            (row.id, row.event_id, row.timestamp, row.changes) for row in records
        ]
        assert len(records) == len({row.operation_id for row in records}) == 32
        assert {row.actor_kind for row in records} == {"user", "agent", "application"}
        assert {row.source for row in records} == {"mcp", "api"}
        assert {row.subject_type for row in records} == {
            "business_term",
            "data_use_contract",
            "data_product",
            "use_case",
        }
        assert all(row.schema_version == 2 and row.changes for row in records)
        assert all(
            row.event_metadata == {"synthetic": True, "seed": audit.SEED_PREFIX}
            for row in records
        )
        links = list(
            db.scalars(
                select(AuditRecordSubject).where(
                    AuditRecordSubject.audit_record_id.in_([row.id for row in records])
                )
            )
        )
        assert len(links) == 48
        assert {(link.subject_type, link.subject_id) for link in links} == {
            ("business_term", str(term.id)),
            ("data_product", str(product.id)),
            ("data_use_contract", str(contract.id)),
            ("use_case", str(use_case.id)),
        }
        filters = AuditSearch(
            data_domain_id=product.domain_id,
            date_from=records[0].timestamp.replace(tzinfo=UTC),
        )
        page = search_records(db, user, filters)
        assert page.statistics.event_count == 32
        assert page.statistics.unique_actors == 3
        assert page.next_cursor is not None
        assert all(item.actor_label for item in page.items)
        assert all(
            item.subject_label
            for item in page.items
            if item.subject_type != "data_use_contract"
        )
        assert all(item.subjects for item in page.items)
        actor_search = search_records(
            db, user, filters.model_copy(update={"q": audit.CLIENT_NAME_PREFIX})
        )
        assert actor_search.statistics.event_count == 16
        assert actor_search.statistics.unique_actors == 2
        clients = list(
            db.scalars(
                select(ExternalClient).where(
                    ExternalClient.name.startswith(audit.CLIENT_NAME_PREFIX)
                )
            )
        )
        assert len(clients) == 2
        assert all(not client.enabled and not client.permissions for client in clients)
        assert (
            list(
                db.scalars(
                    select(ExternalAgentToken).where(
                        ExternalAgentToken.agent_id.in_(
                            [client.id for client in clients]
                        )
                    )
                )
            )
            == []
        )
        for item in (term, product, contract, use_case):
            db.refresh(item)
        assert term.status == "draft"
        assert product.current_published_version is None
        assert contract.status == "proposed"
        assert use_case.strategic_importance is None
    assert audit.seed(db) == audit.SeedResult(created=0, preserved=32)
    with db.begin():
        assert [
            (row.id, row.event_id, row.timestamp, row.changes)
            for row in demo_records(db)
        ] == original
        assert (
            len(
                list(
                    db.scalars(
                        select(ExternalClient).where(
                            ExternalClient.name.startswith(audit.CLIENT_NAME_PREFIX)
                        )
                    )
                )
            )
            == 2
        )


def test_missing_prerequisites_write_nothing(db: Session) -> None:
    """An incomplete demo catalogue must fail visibly without appending partial history."""
    with pytest.raises(RuntimeError, match="missing Customer Data Domain"):
        audit.seed(db)
    with db.begin():
        assert demo_records(db) == []
        assert (
            list(
                db.scalars(
                    select(ExternalClient).where(
                        ExternalClient.name.startswith(audit.CLIENT_NAME_PREFIX)
                    )
                )
            )
            == []
        )


def test_partial_history_adds_only_missing_examples(db: Session) -> None:
    """Previously retained examples keep their identities and timestamps during a retry."""
    user, term, *_ = prerequisites(db)
    with db.begin():
        retained = audit.write_audit_event(
            db,
            AuditEvent(
                category="business",
                operation="update",
                subjects=(AuditSubject("business_term", str(term.id), "primary"),),
                description="Previously retained synthetic demo audit",
                operation_id=f"{audit.SEED_PREFIX}:00",
                correlation_id=audit.SEED_PREFIX,
            ),
            actor=AuditContext.for_principal(user),
        )
    assert audit.seed(db) == audit.SeedResult(created=31, preserved=1)
    with db.begin():
        records = demo_records(db)
        assert len(records) == 32
        assert records[0].id == retained.id
        assert records[0].event_id == retained.event_id
        assert records[0].description == "Previously retained synthetic demo audit"


def test_writer_failure_rolls_back_events_and_clients(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later audit failure must not leave the earlier examples or fictional actors committed."""
    prerequisites(db)
    original = audit.write_audit_event
    calls = 0

    def fail_later(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("Injected writer failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(audit, "write_audit_event", fail_later)
    with pytest.raises(RuntimeError, match="Injected writer failure"):
        audit.seed(db)
    with db.begin():
        assert demo_records(db) == []
        assert (
            list(
                db.scalars(
                    select(ExternalClient).where(
                        ExternalClient.name.startswith(audit.CLIENT_NAME_PREFIX)
                    )
                )
            )
            == []
        )


def test_conflicting_client_is_not_reused(db: Session) -> None:
    """An operator's similarly named client must not acquire synthetic audit attribution."""
    user, *_ = prerequisites(db)
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        db.add(
            ExternalClient(
                name=f"{audit.CLIENT_NAME_PREFIX} Governance Agent",
                description="Operator-owned",
                created_by_id=user.id,
            )
        )
    with pytest.raises(RuntimeError, match="Conflicting Audit Explorer demo identity"):
        audit.seed(db)
    with db.begin():
        assert demo_records(db) == []
