"""Verify the additive model, publication and rerun protections on isolated PostgreSQL."""

from collections import Counter
from collections.abc import Generator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms import service as term_service
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import WorkingRevisionWrite
from app.core.database.session import engine
from app.critical_data_elements.model import CriticalDataElement
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.users.model import User
from scripts import seed_business_layer as seed_script
from scripts.seed_critical_data_elements import seed_cdes
from scripts.seed_reference_data import DOMAINS
from scripts.seed_reference_data import seed as seed_reference

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(migration_catalogue, catalogue_routing) -> Generator[Session, None, None]:
    """Keep reference data, CDEs and the new model inside a disposable transaction."""
    # Each scenario starts with a fresh catalogue so earlier seed rollbacks cannot slow relationship reads.
    with (
        catalogue_routing(migration_catalogue),
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as session,
    ):
        seed_reference(session)
        with session.begin():
            bind_audit_context(
                session, AuditContext.for_system("seed-loader", source="system")
            )
            seed_cdes(session)
        try:
            yield session
        finally:
            transaction.rollback()


def _baseline(db: Session) -> tuple[list[tuple[object, ...]], list[int]]:
    """Track existing term content, review pointers and CDE identities independently of the new model."""
    terms: list[tuple[object, ...]] = [
        tuple(r)
        for r in db.execute(
            select(
                BusinessTerm.id,
                BusinessTerm.name,
                BusinessTerm.definition,
                BusinessTerm.kind,
                BusinessTerm.published_revision_id,
                BusinessTerm.working_revision_id,
                BusinessTerm.business_term_owner_id,
                BusinessTerm.row_version,
            )
            .where(BusinessTerm.kind == "business_term")
            .order_by(BusinessTerm.id)
        )
    ]
    return terms, list(
        db.scalars(select(CriticalDataElement.id).order_by(CriticalDataElement.id))
    )


def test_seed_publishes_connected_models_and_preserves_prior_catalogue(
    db: Session,
) -> None:
    """Create the promised coverage and effective assertions without changing earlier seed records."""
    # Manually maintained Domains must not be rejected or given an invented Business Model.
    customer = db.scalars(select(Domain).where(Domain.name == "Customer")).one()
    manual = Domain(
        name="Independent manual portfolio",
        description="Maintained outside the reference seed.",
        functional_owner_id=customer.functional_owner_id,
    )
    db.add(manual)
    db.commit()
    before = _baseline(db)
    db.commit()
    preview = seed_script.seed(db, dry_run=True)
    assert (
        preview.dry_run
        and preview.objects_created == 6 * len(DOMAINS)
        and preview.attributes_created == 18 * len(DOMAINS)
    )
    assert _baseline(db) == before
    assert not list(
        db.scalars(select(BusinessTerm.id).where(BusinessTerm.kind != "business_term"))
    )
    db.commit()

    result = seed_script.seed(db)
    assert (
        result.collections_created,
        result.objects_created,
        result.attributes_created,
        result.relationship_types_created,
        result.relationships_created,
    ) == (
        len(DOMAINS),
        6 * len(DOMAINS),
        18 * len(DOMAINS),
        4 * len(DOMAINS),
        30 * len(DOMAINS),
    )
    assert not result.preserved
    assert (
        db.get_one(Domain, manual.id).description
        == "Maintained outside the reference seed."
    )
    assert not db.scalar(select(Glossary.id).where(Glossary.domain_id == manual.id))
    assert all(
        len(d.objects) == 6
        and len(d.attributes) == 18
        and d.published_relationships == 30
        for d in result.domains
    )
    assert _baseline(db) == before
    records = list(
        db.scalars(select(BusinessTerm).where(BusinessTerm.kind != "business_term"))
    )
    assert Counter(r.kind for r in records) == {
        "business_object": 6 * len(DOMAINS),
        "business_attribute": 18 * len(DOMAINS),
    }
    assert all(
        r.published_revision_id is not None and r.working_revision_id is None
        for r in records
    )
    glossaries = {g.id: g for g in db.scalars(select(Glossary))}
    terms = {t.id: t for t in db.scalars(select(BusinessTerm))}
    assert all(glossaries[r.glossary_id].is_collection for r in records)
    relationships = list(
        db.scalars(
            select(BusinessTermRelationship).where(
                BusinessTermRelationship.subject_term_id.in_([r.id for r in records])
            )
        )
    )
    assert len(relationships) == 30 * len(DOMAINS) and all(
        r.state == "published" and r.introduced_revision_id is not None
        for r in relationships
    )
    assert all(
        glossaries[terms[r.subject_term_id].glossary_id].domain_id
        == glossaries[terms[r.object_term_id].glossary_id].domain_id
        for r in relationships
    )
    revision_count = len(list(db.scalars(select(BusinessTermRevision.id))))
    db.commit()
    rerun = seed_script.seed(db)
    assert (
        rerun.collections_created,
        rerun.objects_created,
        rerun.attributes_created,
        rerun.relationship_types_created,
        rerun.relationships_created,
    ) == (0, 0, 0, 0, 0)
    assert len(list(db.scalars(select(BusinessTermRevision.id)))) == revision_count
    assert _baseline(db) == before


def test_rerun_preserves_renames_open_reviews_and_retired_relationships(
    db: Session,
) -> None:
    """Find renamed identities through immutable history and never publish human working content."""
    seed_script.seed(db)
    with db.begin():
        record = db.scalars(
            select(BusinessTerm).where(BusinessTerm.name == "Customer Profile")
        ).one()
        actor = db.get(User, record.business_term_owner_id)
        assert actor is not None
        term_service.save_working_revision(
            db,
            record.id,
            WorkingRevisionWrite(
                name="Renamed demo profile",
                definition="A steward's unpublished correction.",
            ),
            actor,
            record.row_version,
            commit=False,
        )
        assert record.working_revision_id is not None
        term_service.publish_working_revision(
            db,
            record.id,
            record.working_revision_id,
            actor,
            record.row_version,
            commit=False,
        )
        term_service.save_working_revision(
            db,
            record.id,
            WorkingRevisionWrite(
                name="Further profile review", definition="Work still being reviewed."
            ),
            actor,
            record.row_version,
            commit=False,
        )
        working_id = record.working_revision_id
        relation = db.scalars(
            select(BusinessTermRelationship).where(
                BusinessTermRelationship.subject_term_id == record.id
            )
        ).first()
        assert relation is not None
        relation.state = "retired"
        relation.retired_revision_id = record.published_revision_id
        relation_id = relation.id
    rerun = seed_script.seed(db)
    assert (
        rerun.objects_created == 0
        and rerun.attributes_created == 0
        and rerun.relationships_created == 0
    )
    preserved_record = db.get(BusinessTerm, record.id)
    preserved_relation = db.get(BusinessTermRelationship, relation_id)
    assert (
        preserved_record is not None and preserved_record.name == "Renamed demo profile"
    )
    assert preserved_record.working_revision_id == working_id
    assert preserved_relation is not None and preserved_relation.state == "retired"
    assert rerun.preserved


def test_late_failure_rolls_back_all_new_domains(db: Session, monkeypatch) -> None:
    """A conflict in the final domain cannot leave the earlier nine partially seeded."""
    original = seed_script._records

    def fail_last(session, model, collection, lead):
        # Simulate a final-domain namesake discovered after earlier domain work was staged.
        if model.domain_key == "int":
            raise RuntimeError("Final-domain conflict")
        return original(session, model, collection, lead)

    monkeypatch.setattr(seed_script, "_records", fail_last)
    with pytest.raises(RuntimeError, match="Final-domain conflict"):
        seed_script.seed(db)
    assert not list(
        db.scalars(select(BusinessTerm.id).where(BusinessTerm.kind != "business_term"))
    )
    assert not list(
        db.scalars(select(Glossary.id).where(Glossary.is_collection.is_(True)))
    )
