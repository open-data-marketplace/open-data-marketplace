"""Insurance demo seed with real PostgreSQL constraints and rollback-isolated transactions."""

from collections import Counter
from collections.abc import Generator
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.business_terms import service as term_service
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.business_values.model import BusinessValue
from app.core.database.base import Base
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.core.security import verify_password
from app.domains.model import Domain
from app.domains.service import list_domain_stewards
from app.glossaries.model import Glossary
from app.main import app
from app.relationships import service as relationship_service
from app.relationships import type_service
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.schemas import RelationshipCreate
from app.use_cases.model import UseCase, UseCaseActivity, UseCaseBusinessTerm
from app.use_cases.strategic_definitions import StrategicImportance
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_catalog import ASSOCIATIONS, CATALOG, HIERARCHIES
from scripts.reference_use_cases import USE_CASES
from scripts.seed_reference_data import (
    DOMAINS,
    FIXTURE_PASSWORD,
    SeedResult,
    email,
    seed,
    username,
)

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    # Exact seed and API counts need a dedicated catalogue isolated from other modules.
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


def seeded_users(db: Session) -> list[User]:
    handles = [
        username(definition, position)
        for definition in DOMAINS
        for position in range(6)
    ]
    return list(db.scalars(select(User).where(User.username.in_(handles))))


def customer_term(db: Session, name: str) -> BusinessTerm:
    """Find Customer reference vocabulary without assuming globally unique names."""
    return db.scalars(
        select(BusinessTerm)
        .join(Glossary)
        .join(Domain, Domain.id == Glossary.domain_id)
        .where(Domain.name == DOMAINS[0].name, BusinessTerm.name == name)
    ).one()


def test_all_definitions_and_synthetic_users_are_stored(db: Session) -> None:
    result = seed(db)
    assert result == SeedResult(
        len(DOMAINS),
        6 * len(DOMAINS),
        5 * len(DOMAINS),
        sum(len(items) for items in CATALOG.values()),
        20 * len(DOMAINS),
        4 * sum(len(items) for items in CATALOG.values()),
        sum(len(HIERARCHIES[d.key]) + len(ASSOCIATIONS[d.key]) for d in DOMAINS),
        use_cases=4 * len(DOMAINS),
        use_case_term_links=sum(
            len(case.terms) for items in USE_CASES.values() for case in items
        ),
    )
    assert [definition.key for definition in DOMAINS[:10]] == [
        "customer",
        "finance",
        "hr",
        "it",
        "re",
        "risk",
        "bank",
        "life",
        "nonlife",
        "int",
    ]
    assert [definition.name for definition in DOMAINS[:10]] == [
        "Customer",
        "Finance",
        "Human Resources",
        "Information Technology",
        "Reinsurance",
        "Risk",
        "Banking",
        "Life & Pensions",
        "Non-Life",
        "International",
    ]
    for definition in DOMAINS:
        domain = db.scalars(select(Domain).where(Domain.name == definition.name)).one()
        assert domain.description == definition.description
        assert domain.description
        assert domain.created_at and domain.updated_at
        parent = (
            db.scalars(select(Domain).where(Domain.name == "International")).one()
            if definition.parent_key
            else None
        )
        assert domain.parent_domain_id == (parent.id if parent else None)

        # Demo publication must use domain authority without granting global roles.
        lead = db.scalars(
            select(User).where(User.username == username(definition, 1))
        ).one()
        publishers = list(
            db.scalars(
                select(BusinessTermRevision.published_by_id)
                .join(
                    BusinessTerm,
                    BusinessTerm.published_revision_id == BusinessTermRevision.id,
                )
                .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
                .where(Glossary.domain_id == domain.id)
            )
        )
        assert len(publishers) == 16
        assert set(publishers) == {lead.id}

    # Demonstration strategy is varied and independent of each Use Case's qualitative benefit.
    cases = {case.name: case for case in db.scalars(select(UseCase))}
    assert cases["Country Regulatory Reporting"].strategic_importance == "critical"
    assert cases["Customer Consent Monitoring"].strategic_importance == "critical"
    assert cases["Claims Fraud Detection"].strategic_importance == "high"
    assert cases["Claims Settlement Optimisation"].strategic_importance == "high"
    assert cases["Customer 360 View"].strategic_importance == "high"
    assert cases["Application Portfolio Optimisation"].strategic_importance == "medium"
    assert cases["Customer Retention Insights"].strategic_importance == "high"
    assert {
        case.name for case in cases.values() if case.strategic_importance is None
    } == {
        definition.name
        for group in USE_CASES.values()
        for definition in group
        if definition.strategic_importance is None
    }
    assert cases["Employee Onboarding Insights"].strategic_importance == "low"
    assert cases["Reinsurance Scenario Analysis"].strategic_importance is None
    assert cases["Cross-Border Customer Insights"].strategic_importance is None
    for case in cases.values():
        if case.strategic_importance is not None:
            domain = db.get(Domain, case.domain_id)
            assert domain is not None
            assert case.strategic_assessed_by_user_id == domain.functional_owner_id
            assert case.strategic_driver_codes
            definition = next(
                item
                for group in USE_CASES.values()
                for item in group
                if item.name == case.name
            )
            assert set(case.strategic_driver_codes) == set(definition.strategic_drivers)
            assert case.strategic_justification == definition.strategic_justification

    users = seeded_users(db)
    assert len(users) == 6 * len(DOMAINS)
    assert len({user.email for user in users}) == 6 * len(DOMAINS)
    assert len({(user.firstname, user.lastname) for user in users}) == 6 * len(DOMAINS)
    assert {user.role for user in users} == {"guest"}
    for user in users:
        assert user.username == user.email.split("@", 1)[0]
        assert user.email.endswith("@example.test")
        assert user.firstname and user.lastname
        assert user.created_at and user.updated_at
        assert verify_password(FIXTURE_PASSWORD, user.password)
    # The deployed schema includes external profile names and preserves disabled accounts.
    user_columns = {
        column["name"]: column
        for column in inspect(db.connection()).get_columns("users")
    }
    assert user_columns["display_name"]["nullable"] is True
    assert user_columns["is_disabled"]["nullable"] is False
    assert not {"key", "slug", "code", "abbreviation"} & set(
        Domain.__table__.columns.keys()
    )


def test_rerun_preserves_glossary_relationship_restrictions(db: Session) -> None:
    # Demo links must not reopen cross-glossary sharing after an owner disables it.
    seed(db)
    glossaries = list(
        db.scalars(
            select(Glossary)
            .join(Domain)
            .where(Domain.name.in_([definition.name for definition in DOMAINS]))
        )
    )
    assert all(
        glossary.allow_incoming_cross_glossary_relationships
        and glossary.allow_outgoing_cross_glossary_relationships
        for glossary in glossaries
    )
    before = set(db.scalars(select(BusinessTermRelationship.id)))
    for glossary in glossaries:
        glossary.allow_incoming_cross_glossary_relationships = False
        glossary.allow_outgoing_cross_glossary_relationships = False
    # Finish the owner's edit before the seed starts its independent transaction.
    db.commit()

    result = seed(db)

    assert result.term_relationships == 0
    assert any(
        "cross-glossary relationships are disabled" in reason
        for reason in result.unsupported_candidates
    )
    assert set(db.scalars(select(BusinessTermRelationship.id))) == before
    assert all(
        not glossary.allow_incoming_cross_glossary_relationships
        and not glossary.allow_outgoing_cross_glossary_relationships
        for glossary in glossaries
    )


def test_memberships_roles_and_existing_steward_response(db: Session) -> None:
    seed(db)
    totals: Counter[str] = Counter()
    for definition in DOMAINS:
        domain = db.scalars(select(Domain).where(Domain.name == definition.name)).one()
        users = list(
            db.scalars(
                select(User)
                .join(
                    UserDomainResponsibility,
                    UserDomainResponsibility.user_id == User.id,
                )
                .where(UserDomainResponsibility.domain_id == domain.id)
            )
        )
        assert len(users) == 6
        owner = next(user for user in users if user.id == domain.functional_owner_id)
        assert owner.username == username(definition, 0)
        assignments = list(
            db.scalars(
                select(UserDomainResponsibility).where(
                    UserDomainResponsibility.domain_id == domain.id
                )
            )
        )
        assert Counter(assignment.role for assignment in assignments) == {
            "data_domain_owner": 1,
            "lead_data_steward": 1,
            "steward": 4,
        }
        assert {assignment.user_id for assignment in assignments} == {
            user.id for user in users
        }
        assert all(
            assignment.created_by_user_id == owner.id for assignment in assignments
        )
        totals.update(assignment.role for assignment in assignments)
        response = list_domain_stewards(domain.id, db, owner)
        assert response.domain_owner.id == owner.id
        assert len(response.assignments) == 5
        assert response.permissions.can_manage_stewards
    assert totals == {
        "data_domain_owner": len(DOMAINS),
        "lead_data_steward": len(DOMAINS),
        "steward": 4 * len(DOMAINS),
    }


def test_repeat_seed_preserves_ids_passwords_and_timestamps(db: Session) -> None:
    seed(db)
    # Compare persisted timestamps at MySQL's column precision, rather than cached insert values.
    db.expire_all()
    before_catalog = {
        name: list(db.execute(select(Base.metadata.tables[name])))
        for name in (
            "glossary",
            "business_term",
            "business_term_revision",
            "business_term_revision_property",
            "relationship_type",
            "business_term_relationship",
            "use_case",
            "use_case_business_term",
            "use_case_strategic_driver",
        )
    }
    before_users = {
        user.id: (user.username, user.password, user.updated_at)
        for user in seeded_users(db)
    }
    before_domains = list(db.execute(select(Domain).order_by(Domain.id)).scalars())
    before_domain_values = {
        domain.id: (domain.name, domain.description, domain.updated_at)
        for domain in before_domains
    }
    before_assignments = list(
        db.execute(
            select(
                UserDomainResponsibility.id,
                UserDomainResponsibility.domain_id,
                UserDomainResponsibility.user_id,
                UserDomainResponsibility.role,
            ).order_by(UserDomainResponsibility.id)
        )
    )
    db.commit()
    assert seed(db) == SeedResult()
    db.expire_all()
    assert {
        user.id: (user.username, user.password, user.updated_at)
        for user in seeded_users(db)
    } == before_users
    assert {
        domain.id: (domain.name, domain.description, domain.updated_at)
        for domain in db.scalars(select(Domain))
    } == before_domain_values
    assert (
        list(
            db.execute(
                select(
                    UserDomainResponsibility.id,
                    UserDomainResponsibility.domain_id,
                    UserDomainResponsibility.user_id,
                    UserDomainResponsibility.role,
                ).order_by(UserDomainResponsibility.id)
            )
        )
        == before_assignments
    )
    for name, rows in before_catalog.items():
        assert list(db.execute(select(Base.metadata.tables[name]))) == rows


def test_unrelated_data_and_existing_domain_relationships_are_preserved(
    db: Session,
) -> None:
    with db.begin():
        prefix = uuid4().hex
        user = User(
            username=prefix,
            email=f"{prefix}@example.test",
            password="not-a-login",
        )
        db.add(user)
        db.flush()
        unrelated = Domain(
            name=prefix,
            description="Manually maintained",
            functional_owner_id=user.id,
        )
        db.add(unrelated)
        db.flush()
        user_responsibility = UserDomainResponsibility(
            domain_id=unrelated.id,
            user_id=user.id,
            role="data_domain_owner",
            created_by_user_id=user.id,
        )
        # Persist the manually assigned authority before exercising catalogue services.
        db.add(user_responsibility)
        manual_glossary = Glossary(
            name=f"{prefix}-manual",
            description="Unrelated manual vocabulary",
            domain_id=unrelated.id,
            glossary_owner_id=user.id,
        )
        db.add(manual_glossary)
        db.flush()
        type_service.add_starter_types(db, manual_glossary.id, user, commit=False)
        manual_terms = [
            term_service.create_term(
                db,
                BusinessTermCreate(
                    name=f"Manual {index}",
                    definition=f"Manual concept {index}.",
                    glossary_id=manual_glossary.id,
                    business_term_owner_id=user.id,
                ),
                user,
                commit=False,
            )
            for index in range(2)
        ]
        manual_type = db.scalars(
            select(RelationshipType).where(
                RelationshipType.glossary_id == manual_glossary.id,
                RelationshipType.key == "related_to",
            )
        ).one()
        manual_relationship = relationship_service.create_relationship(
            db,
            manual_terms[0].id,
            RelationshipCreate(
                relationship_type_id=manual_type.id,
                object_term_id=manual_terms[1].id,
            ),
            user,
            commit=False,
        )
    seed(db)
    with db.begin():
        customer = db.scalars(select(Domain).where(Domain.name == "Customer")).one()
        customer.description = "User-edited description"
        glossary = Glossary(
            name=prefix,
            description="Existing glossary",
            domain_id=customer.id,
            glossary_owner_id=user.id,
        )
        child = Domain(
            name=f"{prefix}-child",
            description="Existing child",
            functional_owner_id=user.id,
            parent_domain_id=customer.id,
        )
        db.add_all([glossary, child])
        db.flush()
        child_responsibility = UserDomainResponsibility(
            domain_id=child.id,
            user_id=user.id,
            role="data_domain_owner",
            created_by_user_id=user.id,
        )
        assignment = UserDomainResponsibility(
            domain_id=customer.id,
            user_id=user.id,
            role="steward",
            created_by_user_id=user.id,
        )
        db.add_all([user_responsibility, child_responsibility, assignment])
    assert seed(db) == SeedResult()
    db.expire_all()
    saved_user = db.get(User, user.id)
    saved_unrelated = db.get(Domain, unrelated.id)
    saved_customer = db.get(Domain, customer.id)
    saved_glossary = db.get(Glossary, glossary.id)
    saved_child = db.get(Domain, child.id)
    saved_assignment = db.get(UserDomainResponsibility, assignment.id)
    saved_manual_glossary = db.get(Glossary, manual_glossary.id)
    saved_manual_terms = [db.get(BusinessTerm, term.id) for term in manual_terms]
    saved_manual_relationship = db.get(BusinessTermRelationship, manual_relationship.id)
    assert saved_user is not None
    assert saved_unrelated is not None
    assert saved_customer is not None
    assert saved_glossary is not None
    assert saved_child is not None
    assert saved_assignment is not None
    assert saved_manual_glossary is not None
    assert all(term is not None for term in saved_manual_terms)
    assert saved_manual_relationship is not None
    assert any(
        responsibility.domain_id == unrelated.id
        for responsibility in saved_user.roles_and_responsibilities
    )
    assert saved_unrelated.description == "Manually maintained"
    assert saved_customer.description == "User-edited description"
    assert saved_glossary.domain_id == customer.id
    assert saved_child.parent_domain_id == customer.id
    assert saved_assignment.user_id == user.id
    assert saved_manual_glossary.description == "Unrelated manual vocabulary"
    assert [term.definition for term in saved_manual_terms if term is not None] == [
        "Manual concept 0.",
        "Manual concept 1.",
    ]
    assert saved_manual_relationship.state == "draft"


@pytest.mark.parametrize("conflict", ["domain_owner", "email", "username"])
def test_conflicts_abort_the_entire_seed_without_overwriting(
    db: Session, conflict: str
) -> None:
    definition = DOMAINS[-1]
    with db.begin():
        user = User(
            username=username(definition, 0) if conflict == "username" else uuid4().hex,
            email=email(*definition.people[0])
            if conflict == "email"
            else "manual@example.test",
            password="not-a-login",
        )
        db.add(user)
        db.flush()
        if conflict == "domain_owner":
            db.add(
                Domain(
                    name=definition.name,
                    description="Manual International",
                    functional_owner_id=user.id,
                )
            )
    with pytest.raises(
        RuntimeError, match="Conflicting demo|different functional owner"
    ):
        seed(db)
    assert not seeded_users(db) or conflict == "username"
    assert (
        db.scalar(
            select(func.count()).select_from(Domain).where(Domain.name == "Customer")
        )
        == 0
    )
    db.refresh(user)
    assert user.password == "not-a-login"
    assert user.roles_and_responsibilities == []


def test_conflicting_steward_role_is_not_overwritten(db: Session) -> None:
    seed(db)
    with db.begin():
        lead = db.scalars(
            select(User).where(User.username == username(DOMAINS[0], 1))
        ).one()
        assignment = db.scalars(
            select(UserDomainResponsibility).where(
                UserDomainResponsibility.user_id == lead.id
            )
        ).one()
        assignment.role = "steward"
    with pytest.raises(RuntimeError, match="Conflicting stewardship"):
        seed(db)
    db.refresh(assignment)
    assert assignment.role == "steward"


def test_missing_reference_steward_assignment_is_restored(db: Session) -> None:
    seed(db)
    with db.begin():
        steward = db.scalars(
            select(User).where(User.username == username(DOMAINS[0], 2))
        ).one()
        assignment = db.scalars(
            select(UserDomainResponsibility).where(
                UserDomainResponsibility.user_id == steward.id
            )
        ).one()
        db.delete(assignment)
    assert seed(db) == SeedResult(0, 0, 1)
    users = seeded_users(db)
    assert len(users) == 6 * len(DOMAINS)
    assert len({user.email for user in users}) == 6 * len(DOMAINS)
    db.commit()
    assert seed(db) == SeedResult()


def test_ambiguous_domain_names_abort_without_creating_records(db: Session) -> None:
    with db.begin():
        user = User(
            username=uuid4().hex,
            email="manual@example.test",
            password="not-a-login",
        )
        db.add(user)
        db.flush()
        db.add_all(
            Domain(
                name=DOMAINS[-1].name,
                description=f"Manual domain {index}",
                functional_owner_id=user.id,
            )
            for index in range(2)
        )
    with pytest.raises(RuntimeError, match="Multiple domains"):
        seed(db)
    assert seeded_users(db) == []
    assert (
        db.scalar(
            select(func.count())
            .select_from(Domain)
            .where(Domain.name == DOMAINS[-1].name)
        )
        == 2
    )


def test_catalog_totals_content_ownership_and_graph_thresholds(db: Session) -> None:
    result = seed(db)
    assert result.unsupported_candidates == ()
    expected_glossaries = [len(CATALOG[domain.key]) for domain in DOMAINS]
    all_term_ids: set[int] = set()
    triples: set[tuple[int, int, int]] = set()
    relationship_count = 0
    for domain_definition, glossary_total in zip(
        DOMAINS, expected_glossaries, strict=True
    ):
        domain = db.scalars(
            select(Domain).where(Domain.name == domain_definition.name)
        ).one()
        glossaries = list(
            db.scalars(select(Glossary).where(Glossary.domain_id == domain.id))
        )
        assert len(glossaries) == glossary_total
        assert {g.name for g in glossaries} == {
            g.name for g in CATALOG[domain_definition.key]
        }
        lead = db.scalars(
            select(User).where(User.username == username(domain_definition, 1))
        ).one()
        terms: dict[str, BusinessTerm] = {}
        for definition in CATALOG[domain_definition.key]:
            glossary = next(g for g in glossaries if g.name == definition.name)
            assert glossary.glossary_owner_id == lead.id
            assert glossary.status == "public"
            assert glossary.description == definition.description
            stored = list(
                db.scalars(
                    select(BusinessTerm).where(BusinessTerm.glossary_id == glossary.id)
                )
            )
            assert {term.name: term.definition for term in stored} == dict(
                definition.terms
            )
            assert stored
            terms.update((term.name, term) for term in stored)
            types = list(
                db.scalars(
                    select(RelationshipType).where(
                        RelationshipType.glossary_id == glossary.id
                    )
                )
            )
            assert len(types) == len(type_service.STARTER_TYPES) == 4
            for default in type_service.STARTER_TYPES:
                relationship_type = next(t for t in types if t.key == default.key)
                for field in (
                    "label",
                    "inverse_label",
                    "hierarchical",
                    "acyclic",
                    "allow_self",
                ):
                    assert getattr(relationship_type, field) == getattr(default, field)
        assert len(terms) == 20
        all_term_ids.update(term.id for term in terms.values())
        assert Counter(term.status for term in terms.values()) == {
            "published": 16,
            "draft": 4,
        }
        expected_owners = {
            db.scalars(
                select(User).where(User.username == username(domain_definition, i))
            )
            .one()
            .id
            for i in range(2, 6)
        }
        assert Counter(term.business_term_owner_id for term in terms.values()) == {
            identifier: 5 for identifier in expected_owners
        }
        for term in terms.values():
            revision_id = term.published_revision_id or term.working_revision_id
            revision = db.get(BusinessTermRevision, revision_id)
            assert revision is not None
            assert revision.name == term.name and revision.definition == term.definition
            assert revision.state == term.status
            assert not term.archived and term.current
            assert (term.published_revision_id is not None) == (
                term.status == "published"
            )
            assert (term.working_revision_id is not None) == (term.status == "draft")
        by_id = {term.id: term for term in terms.values()}
        edges = list(
            db.scalars(
                select(BusinessTermRelationship).where(
                    BusinessTermRelationship.subject_term_id.in_(by_id)
                )
            )
        )
        assert len(edges) >= 15
        participating: set[int] = set()
        hierarchical = associative = cross_glossary = 0
        stored_directions: set[tuple[str, str, str]] = set()
        for edge in edges:
            assert edge.object_term_id in by_id
            assert edge.subject_term_id != edge.object_term_id
            source, target = by_id[edge.subject_term_id], by_id[edge.object_term_id]
            relationship_type = db.get(RelationshipType, edge.relationship_type_id)
            assert relationship_type is not None
            assert relationship_type.key in {"is_a", "part_of", "related_to"}
            assert (
                edge.owning_glossary_id
                == relationship_type.glossary_id
                == source.glossary_id
            )
            triple = (source.id, relationship_type.id, target.id)
            assert triple not in triples
            triples.add(triple)
            stored_directions.add((source.name, relationship_type.key, target.name))
            participating.update((source.id, target.id))
            hierarchical += relationship_type.hierarchical
            associative += not relationship_type.hierarchical
            cross_glossary += source.glossary_id != target.glossary_id
            assert edge.state == source.status
            assert edge.introduced_revision_id == source.published_revision_id
        assert hierarchical >= 5 and associative >= 10
        assert cross_glossary >= 2
        assert len(participating) / len(terms) >= 0.75
        assert stored_directions == set(HIERARCHIES[domain_definition.key]) | {
            (source, "related_to", target)
            for source, target in ASSOCIATIONS[domain_definition.key]
        }
        relationship_count += len(edges)
    assert len(all_term_ids) == 20 * len(DOMAINS)
    assert relationship_count == sum(
        len(HIERARCHIES[d.key]) + len(ASSOCIATIONS[d.key]) for d in DOMAINS
    )


def test_catalog_is_exposed_through_existing_apis(db: Session) -> None:
    seed(db)
    # Autoanalyze cannot see this transaction's seeded Glossary graph or its permissions.
    db.execute(
        text(
            "ANALYZE business_term_relationship, business_term, glossary, "
            "relationship_type, user_domain_responsibility"
        )
    )
    czechia = next(definition for definition in DOMAINS if definition.key == "cz")
    reader = db.scalars(select(User).where(User.username == username(czechia, 0))).one()
    customer = db.scalars(select(Domain).where(Domain.name == "Customer")).one()
    party = customer_term(db, "Party")
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: reader
    try:
        client = TestClient(app)
        # Existing response contracts retain country parentage and the people's original spelling.
        response = client.get("/auth/me")
        assert response.status_code == 200, response.text
        assert response.json()["lastname"] == "Nováková"
        response = client.get("/domains")
        assert response.status_code == 200, response.text
        domains = {item["name"]: item for item in response.json()}
        assert len(domains) == len(DOMAINS)
        assert {
            name
            for name, item in domains.items()
            if item["parent_domain_id"] == domains["International"]["id"]
        } == {definition.name for definition in DOMAINS if definition.parent_key}
        response = client.get("/domains", params={"root_only": True})
        assert response.status_code == 200, response.text
        assert {item["name"] for item in response.json()} == {
            definition.name for definition in DOMAINS if not definition.parent_key
        }
        response = client.get("/glossaries", params={"domain_id": customer.id})
        assert response.status_code == 200, response.text
        assert len(response.json()) == 3
        glossary = next(
            item for item in response.json() if item["name"] == "Customer & Party"
        )
        response = client.get(
            f"/glossaries/{glossary['id']}/terms", params={"limit": 200}
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 8
        response = client.get(f"/business-terms/{party.id}/published")
        assert response.status_code == 200, response.text
        assert response.json()["definition"] == CATALOG["customer"][0].terms[0][1]
        response = client.get(f"/business-terms/{party.id}/relationships")
        assert response.status_code == 200, response.text
        assert any(
            item["subject_name"] == "Customer"
            and item["object_name"] == "Party"
            and item["direction"] == "incoming"
            and item["type_inverse_label"] == "has subtype"
            for item in response.json()
        )
        response = client.get(f"/glossaries/{glossary['id']}/graph")
        assert response.status_code == 200, response.text
        assert response.json()["total_edges"] >= 4
        cursor = response.json()["truncation"]["next_cursor"]
        assert cursor
        response = client.get(
            f"/glossaries/{glossary['id']}/graph", params={"cursor": cursor}
        )
        assert response.status_code == 200, response.text
        assert response.json()["edges"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize("customization", ["retired", "inverse_label"])
def test_incompatible_starter_candidates_are_reported_not_replaced(
    db: Session, customization: str
) -> None:
    seed(db)
    with db.begin():
        relationship_type = db.scalars(
            select(RelationshipType)
            .join(Glossary)
            .where(
                Glossary.name == "Customer & Party",
                RelationshipType.key == "is_a",
            )
        ).one()
        if customization == "retired":
            relationship_type.state = "retired"
        else:
            relationship_type.inverse_label = "Custom inverse"
    result = seed(db)
    assert result.term_relationships == result.relationship_types == 0
    assert len(result.unsupported_candidates) == 4
    assert all(
        "Party" in message and "is_a" in message
        for message in result.unsupported_candidates
    )
    db.refresh(relationship_type)
    if customization == "retired":
        assert relationship_type.state == "retired"
    else:
        assert relationship_type.inverse_label == "Custom inverse"


def test_manual_content_drafts_and_retired_relationships_are_preserved(
    db: Session,
) -> None:
    seed(db)
    term = customer_term(db, "Customer")
    owner = db.get(User, term.business_term_owner_id)
    assert owner is not None
    term_service.save_working_revision(
        db,
        term.id,
        WorkingRevisionWrite(
            name=term.name, definition="Manually reviewed definition."
        ),
        owner,
        term.row_version,
    )
    working_id = term.working_revision_id
    db.commit()
    with db.begin():
        edges = list(
            db.scalars(
                select(BusinessTermRelationship).where(
                    BusinessTermRelationship.subject_term_id == term.id,
                )
            )
        )
        edge, missing = edges[:2]
        edge.state = "retired"
        missing_type_id = missing.relationship_type_id
        missing_target_id = missing.object_term_id
        db.delete(missing)
        glossary = db.get(Glossary, term.glossary_id)
        assert glossary is not None
        glossary.description = "Manually maintained glossary"
    result = seed(db)
    assert result.business_terms == result.glossaries == 0
    assert result.term_relationships == 1
    assert len(result.unsupported_candidates) == 1
    assert "relationship was retired" in result.unsupported_candidates[0]
    db.refresh(term)
    db.refresh(edge)
    assert term.working_revision_id == working_id
    revision = db.get(BusinessTermRevision, working_id)
    assert revision is not None
    assert revision.definition == "Manually reviewed definition."
    assert glossary.description == "Manually maintained glossary"
    assert edge.state == "retired"
    restored = db.scalars(
        select(BusinessTermRelationship).where(
            BusinessTermRelationship.subject_term_id == term.id,
            BusinessTermRelationship.relationship_type_id == missing_type_id,
            BusinessTermRelationship.object_term_id == missing_target_id,
        )
    ).one()
    assert restored.state == "draft"
    assert restored.introduced_revision_id is None


def test_late_catalog_conflict_rolls_back_all_reference_data(db: Session) -> None:
    original = CATALOG["int"]
    duplicate = replace(
        original[-1], terms=(*original[-1].terms, original[-1].terms[0])
    )
    # A conflicting owner for a repeated term must fail after earlier domains.
    with (
        patch.dict(CATALOG, {"int": (*original[:-1], duplicate)}),
        pytest.raises(RuntimeError, match="different owner"),
    ):
        seed(db)
    assert seeded_users(db) == []
    assert (
        db.scalar(
            select(func.count()).select_from(Domain).where(Domain.name == "Customer")
        )
        == 0
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(Glossary)
            .where(Glossary.name == "Customer & Party")
        )
        == 0
    )


def test_use_case_catalog_counts_links_owners_statuses_and_existing_apis(
    db: Session,
) -> None:
    result = seed(db)
    assert result.use_cases == 4 * len(DOMAINS)
    assert result.use_case_term_links == sum(
        len(case.terms) for items in USE_CASES.values() for case in items
    )
    counts: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    pairs: set[tuple[int, int]] = set()
    case_ids: set[int] = set()
    for domain_definition in DOMAINS:
        domain = db.scalars(
            select(Domain).where(Domain.name == domain_definition.name)
        ).one()
        cases = list(db.scalars(select(UseCase).where(UseCase.domain_id == domain.id)))
        assert len(cases) == 4
        assert {c.name for c in cases} == {
            d.name for d in USE_CASES[domain_definition.key]
        }
        for position, definition in enumerate(USE_CASES[domain_definition.key]):
            case = next(item for item in cases if item.name == definition.name)
            case_ids.add(case.id)
            assert case.description == definition.description
            assert case.type == definition.type
            assert case.business_objective == definition.business_objective
            assert (
                db.scalar(
                    select(BusinessValue.description).where(
                        BusinessValue.use_case_id == case.id
                    )
                )
                == definition.expected_value
            )
            assert case.created_at and case.updated_at
            owner = db.get(User, case.use_case_owner_id)
            assert owner is not None
            # Use Case accountability is shared across the domain owner, lead and Stewards.
            assert owner.username == username(domain_definition, position)
            terms = list(
                db.scalars(
                    select(BusinessTerm)
                    .join(UseCaseBusinessTerm)
                    .where(UseCaseBusinessTerm.use_case_id == case.id)
                )
            )
            assert len(terms) >= 4
            assert {term.name for term in terms} == set(definition.terms)
            for term in terms:
                pair = (case.id, term.id)
                assert pair not in pairs
                pairs.add(pair)
                glossary = db.get(Glossary, term.glossary_id)
                assert glossary is not None
                assert glossary.domain_id == domain.id
            counts[case.type] += 1
            statuses[case.status] += 1
    assert counts == Counter(
        case.type for items in USE_CASES.values() for case in items
    )
    assert statuses == {
        "active": 2 * len(DOMAINS),
        "proposed": len(DOMAINS),
        "retired": len(DOMAINS),
    }
    reader = db.scalars(
        select(User).where(User.username == username(DOMAINS[0], 0))
    ).one()
    reader_domain = db.scalars(
        select(Domain).where(Domain.functional_owner_id == reader.id)
    ).one()
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: reader
    try:
        client = TestClient(app)
        response = client.get("/use-cases", params={"limit": 100})
        assert response.status_code == 200, response.text
        assert case_ids <= {item["id"] for item in response.json()["items"]}
        for case_id in case_ids:
            response = client.get(f"/use-cases/{case_id}")
            assert response.status_code == 200, response.text
            assert len(response.json()["business_terms"]) >= 4
            assert response.json()["use_case_owner_id"]
        response = client.get(
            "/use-cases",
            params={
                "domain_ids": reader_domain.id,
                "types": "offensive",
                "limit": 1,
                "offset": 1,
                "sort": "name-asc",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 3
        assert len(response.json()["items"]) == 1
        response = client.get(
            "/use-cases", params={"search": "Customer Consent Monitoring"}
        )
        assert response.status_code == 200 and response.json()["total"] == 1
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_demo_activities_are_bounded_inherited_and_idempotent(db: Session) -> None:
    # Every seeded Use Case gets a small set of documented reasons to consume data.
    seed(db)
    counts = dict(
        db.execute(
            select(UseCaseActivity.use_case_id, func.count()).group_by(
                UseCaseActivity.use_case_id
            )
        ).all()
    )
    assert set(counts) == set(db.scalars(select(UseCase.id)))
    assert set(counts.values()) == {1, 2, 3}
    activities = list(db.scalars(select(UseCaseActivity).order_by(UseCaseActivity.id)))
    assert all(row.name.strip() and row.description.strip() for row in activities)
    assert all(row.owner_id == row.use_case.use_case_owner_id for row in activities)
    assert all(row.owner_override_id is None for row in activities)
    ids = [row.id for row in activities]

    # Reruns also top up a Use Case missing one of its examples without duplicating the others.
    candidate = next(row for row in activities if counts[row.use_case_id] == 3)
    candidate_id = candidate.id
    db.delete(candidate)
    db.commit()
    seed(db)
    with db.begin():
        actual = set(db.scalars(select(UseCaseActivity.id)))
    assert len(actual) == len(ids)
    assert set(ids) - actual == {candidate_id}
    seed(db)
    assert set(db.scalars(select(UseCaseActivity.id))) == actual


def test_use_case_seed_preserves_manual_content_and_unrelated_links(
    db: Session,
) -> None:
    seed(db)
    with db.begin():
        case = db.scalars(
            select(UseCase).where(UseCase.name == "Customer 360 View")
        ).one()
        case.description = "Manually maintained description"
        case.status = "retired"
        manual = UseCase(
            name=uuid4().hex,
            description="Unrelated use case",
            business_objective="Manual objective",
            type="defensive",
            status="active",
            domain_id=case.domain_id,
            use_case_owner_id=case.use_case_owner_id,
        )
        db.add(manual)
        db.flush()
        target = customer_term(db, "Customer")
        manual_link = UseCaseBusinessTerm(
            use_case_id=manual.id, business_term_id=target.id
        )
        db.add(manual_link)
        # Seeding must preserve separately authored benefits on unrelated Use Cases.
        manual_benefit = BusinessValue(
            use_case_id=manual.id,
            name="Manual benefit",
            value_type="QUALITATIVE",
            category="OTHER",
            frequency="ONE_OFF",
            impact="MEDIUM",
            description="Manual value",
            source="MANUAL",
        )
        db.add(manual_benefit)
        extra = customer_term(db, "Customer Consent")
        extra_link = UseCaseBusinessTerm(use_case_id=case.id, business_term_id=extra.id)
        db.add(extra_link)
    assert seed(db) == SeedResult()
    db.refresh(case)
    assert (
        case.description == "Manually maintained description"
        and case.status == "retired"
    )
    saved_manual = db.get(UseCase, manual.id)
    saved_manual_link = db.get(UseCaseBusinessTerm, manual_link.id)
    saved_extra_link = db.get(UseCaseBusinessTerm, extra_link.id)
    assert saved_manual is not None
    assert saved_manual_link is not None
    assert saved_extra_link is not None
    assert db.get_one(BusinessValue, manual_benefit.id).description == "Manual value"
    assert saved_manual_link.business_term_id == target.id
    assert saved_extra_link.business_term_id == extra.id


@pytest.mark.parametrize(
    "manual_kind", ["importance", "justification", "drivers", "assessor"]
)
def test_seed_preserves_partial_manual_strategy(db: Session, manual_kind: str) -> None:
    # Even one manually maintained strategic field makes the record ineligible for seed backfill.
    seed(db)
    with db.begin():
        case = db.scalars(
            select(UseCase).where(UseCase.name == "Customer 360 View")
        ).one()
        assessor = case.strategic_assessed_by_user_id
        case.strategic_importance = (
            StrategicImportance.LOW if manual_kind == "importance" else None
        )
        case.strategic_justification = (
            "Manual assessment awaiting review."
            if manual_kind == "justification"
            else None
        )
        case.strategic_assessed_at = None
        case.strategic_assessed_by_user_id = (
            assessor if manual_kind == "assessor" else None
        )
        if manual_kind != "drivers":
            case.strategy_links = []
    before = (
        case.strategic_importance,
        case.strategic_justification,
        case.strategic_assessed_by_user_id,
        set(case.strategic_driver_codes),
    )
    assert seed(db) == SeedResult()
    db.refresh(case)
    assert (
        case.strategic_importance,
        case.strategic_justification,
        case.strategic_assessed_by_user_id,
        set(case.strategic_driver_codes),
    ) == before
    assert case.strategic_assessed_at is None
