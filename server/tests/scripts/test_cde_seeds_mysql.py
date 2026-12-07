"""Real source seeds and CDE governance in rollback-isolated PostgreSQL transactions."""

from collections import Counter
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.critical_data_elements import service
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.domains.model import Domain
from app.main import app
from app.tags.models import Tag, TagAssignment
from app.users.model import User
from scripts.reference_cdes import designations
from scripts.seed_critical_data_elements import seed_cdes
from scripts.seed_reference_data import DOMAINS
from scripts.seed_reference_data import seed as seed_reference
from tests.scripts.test_tag_seeds_mysql import db as seed_db
from tests.scripts.test_tag_seeds_mysql import prepare

# This existing fixture rolls back every seed savepoint and never resets the application's own database.
db = seed_db
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)


def administrator(db: Session) -> str:
    # This is test authentication infrastructure, never a new demo account or a promoted reference user.
    user = User(
        username="cde-seed-test-admin",
        firstname="Test",
        lastname="Administrator",
        email="cde-seed-test-admin@example.test",
        password="not-a-login-password",
        role="admin",
    )
    db.add(user)
    db.flush()
    return user.username


def snapshot(db: Session) -> tuple:
    # Compare persisted content and attribution as well as counts, including human modifications.
    return tuple(db.execute(select(*CDE.__table__.c).order_by(CDE.id)).all())


def test_full_sequence_scopes_metadata_api_and_idempotency(db: Session):
    # Run actual reference, technical, Product, Tag and Comment seeds before the new CDE phase.
    prepare(db)
    with db.begin():
        username = administrator(db)
        first = seed_cdes(db, username)
        plan = designations()
        assert (first.created, first.skipped, first.unavailable) == (len(plan), 0, ())
        assert first.tag_assignments == 43
        links = list(
            db.scalars(
                select(TagAssignment)
                .where(TagAssignment.entity_type == "critical_data_element")
                .order_by(TagAssignment.id)
            )
        )
        assert len(links) == 43
        assert len({link.entity_id for link in links}) == 20
        assert len({(link.tag_id, link.entity_id) for link in links}) == 43
        tag_snapshot = tuple((link.id, link.tag_id, link.entity_id) for link in links)

        rows = list(db.scalars(select(CDE)))
        assert len({(r.business_term_id, r.data_domain_id) for r in rows}) == len(plan)
        assert sum(r.data_domain_id is None for r in rows) == 8
        assert Counter(r.criticality for r in rows) == Counter(
            item.criticality for item in plan
        )
        assert Counter(r.status for r in rows) == Counter(item.status for item in plan)
        names = {domain.id: domain.name for domain in db.scalars(select(Domain))}
        assert Counter(names[r.data_domain_id] for r in rows if r.data_domain_id) == {
            definition.name: 4 for definition in DOMAINS
        }
        assert len({r.owner_id for r in rows}) == len(DOMAINS) and len(
            {r.steward_id for r in rows}
        ) == 4 * len(DOMAINS)
        for row in rows:
            actor = db.get(User, row.created_by)
            assert actor is not None
            assert service.readable_term(db, actor, row.business_term_id)
            service.require_manage(
                db, actor, row.data_domain_id, decision=row.status != "PROPOSED"
            )
            assert row.created_at <= row.updated_at
            assert (row.approved_at is None) == (row.status == "PROPOSED")
            assert row.row_version == (
                3 if row.status == "RETIRED" else 2 if row.status == "APPROVED" else 1
            )
            if row.retired_at:
                assert (
                    row.approved_at is not None
                    and row.created_at < row.approved_at < row.retired_at
                )
        before = snapshot(db)
        actor = db.scalar(select(User).where(User.username == username))
    with db.begin():
        again = seed_cdes(db, username)
        assert (
            again.created == 0 and again.skipped == len(plan) and snapshot(db) == before
        )
        assert again.tag_assignments == 0
        assert (
            tuple(
                db.execute(
                    select(
                        TagAssignment.id, TagAssignment.tag_id, TagAssignment.entity_id
                    )
                    .where(TagAssignment.entity_type == "critical_data_element")
                    .order_by(TagAssignment.id)
                ).all()
            )
            == tag_snapshot
        )
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        with TestClient(app) as client:
            stats = client.get("/api/critical-data-elements/statistics")
            assert stats.status_code == 200
            assert (
                stats.json()["total"] == len(plan) and stats.json()["enterprise"] == 8
            )
            assert (
                client.get(
                    "/api/critical-data-elements", params={"enterprise_only": True}
                ).json()["total"]
                == 8
            )
            assert client.get(
                "/api/critical-data-elements", params={"enterprise_only": False}
            ).json()["total"] == 4 * len(DOMAINS)
    finally:
        app.dependency_overrides.clear()


def test_domain_only_default_reports_missing_enterprise_authority(db: Session):
    # The reference seed has no global administrator; existing domain responsibilities never become enterprise rights.
    seed_reference(db)
    with db.begin():
        result = seed_cdes(db)
        assert result.created == 4 * len(DOMAINS) and len(result.unavailable) == 8
        assert all("administrator" in message for message in result.unavailable)
        assert (
            db.scalar(
                select(func.count())
                .select_from(CDE)
                .where(CDE.data_domain_id.is_(None))
            )
            == 0
        )
    with db.begin():
        again = seed_cdes(db)
        assert (
            again.created == 0
            and again.skipped == 4 * len(DOMAINS)
            and len(again.unavailable) == 8
        )


def test_user_edits_and_manual_scopes_remain_untouched(db: Session):
    # A seed rerun preserves manual decisions even where the natural key is part of its own plan.
    seed_reference(db)
    with db.begin():
        username = administrator(db)
        seed_cdes(db, username)
        row = db.scalar(select(CDE).where(CDE.data_domain_id.is_not(None)))
        assert row is not None
        row.justification = "Business owner amended this governance rationale."
        row.row_version += 1
        other = CDE(
            business_term_id=row.business_term_id,
            data_domain_id=db.scalar(
                select(Domain.id).where(Domain.id != row.data_domain_id)
            ),
            criticality="MEDIUM",
            justification="Independent cross-domain governance proposal.",
            created_by=row.created_by,
        )
        db.add(other)
        db.flush()
        # Manual links on a scope outside the seed selection and curated Tag display values remain human-owned.
        manual_tag = db.scalar(select(Tag).where(Tag.slug == "gdpr"))
        assert manual_tag is not None
        manual_tag.description = "Privacy team refined this description."
        db.add(
            TagAssignment(
                tag_id=manual_tag.id,
                entity_type="critical_data_element",
                entity_id=other.id,
            )
        )
        db.flush()
        manual_identity = other.id
        before_links = tuple(
            db.execute(
                select(TagAssignment.id, TagAssignment.tag_id, TagAssignment.entity_id)
                .where(TagAssignment.entity_type == "critical_data_element")
                .order_by(TagAssignment.id)
            ).all()
        )
        before = snapshot(db)
    with db.begin():
        assert seed_cdes(db, username).created == 0
        assert snapshot(db) == before
        assert (
            tuple(
                db.execute(
                    select(
                        TagAssignment.id, TagAssignment.tag_id, TagAssignment.entity_id
                    )
                    .where(TagAssignment.entity_type == "critical_data_element")
                    .order_by(TagAssignment.id)
                ).all()
            )
            == before_links
        )
        assert (
            db.scalar(select(Tag.description).where(Tag.slug == "gdpr"))
            == "Privacy team refined this description."
        )
        assert db.scalar(
            select(TagAssignment.id).where(
                TagAssignment.entity_type == "critical_data_element",
                TagAssignment.entity_id == manual_identity,
            )
        )


def test_missing_dependency_and_denied_participant_fail_before_writes(db: Session):
    # Preflight validates every source identity and authority before staging any designation.
    from app.business_terms.models.term import BusinessTerm
    from app.glossaries.model import Glossary

    seed_reference(db)
    with db.begin():
        term = db.scalar(
            # Target the declared Customer glossary rather than a namesake in another Data Domain.
            select(BusinessTerm)
            .join(Glossary)
            .join(Domain)
            .where(
                Domain.name == "Customer",
                Glossary.name
                == next(
                    item.glossary
                    for item in designations()
                    if item.domain == "customer" and item.term == "Customer Identifier"
                ),
                BusinessTerm.name == "Customer Identifier",
            )
        )
        assert term is not None
        term.name = "Human renamed customer identifier"
    with pytest.raises(RuntimeError, match="expected one Business Term"), db.begin():
        seed_cdes(db)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(CDE)) == 0
        term.name = "Customer Identifier"
        db.flush()
        with pytest.raises(RuntimeError, match="global administrator"):
            seed_cdes(db, "emma.vandijk")


def test_late_integrity_failure_rolls_back_whole_cde_phase(db: Session):
    # Unexpected write failures propagate to the transaction owner rather than leaving partial governance data.
    from sqlalchemy.exc import IntegrityError

    from app.critical_data_elements.repository import insert

    seed_reference(db)
    calls = 0

    def fail_late(session, row):
        # A database failure after several valid inserts must remove those inserts too.
        nonlocal calls
        calls += 1
        if calls == 5:
            raise IntegrityError(
                "injected seed constraint failure", {}, Exception("test")
            )
        insert(session, row)

    with (
        patch(
            "scripts.seed_critical_data_elements.repository.insert",
            side_effect=fail_late,
        ),
        pytest.raises(IntegrityError),
        db.begin(),
    ):
        seed_cdes(db)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(CDE)) == 0


@pytest.mark.parametrize("disabled", [True, False])
def test_changed_reference_authority_is_not_bypassed(db: Session, disabled: bool):
    # The seed never turns a disabled or de-authorized lead into a valid approver.
    from sqlalchemy import delete

    from app.users.domain_responsibility import UserDomainResponsibility

    seed_reference(db)
    with db.begin():
        lead = db.scalar(select(User).where(User.username == "thomas.deboer"))
        assert lead is not None
        if disabled:
            lead.is_disabled = True
        else:
            db.execute(
                delete(UserDomainResponsibility).where(
                    UserDomainResponsibility.user_id == lead.id
                )
            )
    with (
        pytest.raises(RuntimeError, match="enabled User|governance authority"),
        db.begin(),
    ):
        seed_cdes(db)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(CDE)) == 0
