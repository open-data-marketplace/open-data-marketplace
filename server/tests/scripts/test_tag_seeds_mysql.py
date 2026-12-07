"""Run authoritative seed scripts only against an explicitly isolated PostgreSQL test database."""

from collections import Counter
from collections.abc import Iterator
from datetime import timedelta
from unittest.mock import patch

import pytest
from alembic.config import Config
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.assets.service import _utcnow
from app.core.database.session import engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.service import apply_source_default_assignments
from app.tags import assignment_repository
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from scripts.reference_tags import TAGS
from scripts.seed_critical_data_elements import seed_cdes
from scripts.seed_data_products import prepare_domain_assets, seed_products
from scripts.seed_reference_data import seed as seed_reference
from scripts.seed_tags import BUSINESS_TYPES, seed_tags
from scripts.seed_unity_catalog_demo import SOURCE_CODE
from scripts.seed_unity_catalog_demo import seed as seed_technical
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test; never run against application data",
)


@pytest.fixture
def db(mysql_catalogue: tuple[Engine, Config]) -> Iterator[Session]:
    # Each scenario sees only its own seeded records; every committed seed savepoint rolls back at teardown.
    catalogue, _config = mysql_catalogue
    with catalogue.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session:
            yield session
        transaction.rollback()


def prepare(db: Session, products: bool = True) -> int:
    # Execute actual seed definitions, with a synthetic successful scan receipt for their declared Assets only.
    seed_reference(db)
    seed_technical(db)
    seed_policy_administrator(db)
    prepare_domain_assets(db)
    with db.begin():
        source = db.scalar(select(SourceSystem).where(SourceSystem.code == SOURCE_CODE))
        assert source is not None
        # The Product plan needs 47 distinct table outputs; the small Unity sample has only 25.
        # Extend this test source without changing the authoritative Unity demonstration catalogue.
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        db.add_all(
            Asset(
                asset_type_id=table_type.id,
                name=f"zz_seed_output_{index:02}",
                origin="discovered",
                status="active",
                source_system_id=source.id,
                external_qualified_name=f"{SOURCE_CODE}.seed.output_{index:02}",
                last_seen_at=_utcnow(),
                metadata_json={
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            )
            for index in range(25)
        )
        run = SourceSystemSyncRun(
            source_system_id=source.id,
            trigger_type="manual",
            status="succeeded",
            started_at=_utcnow() - timedelta(minutes=5),
            completed_at=_utcnow(),
        )
        db.add(run)
        db.flush()
        run_id = run.id
    if products:
        seed_products(db, SOURCE_CODE, run_id)
        # Admit governance walkthroughs only after Product setup; rollback cases must retain the pre-Product scope.
        with db.begin():
            source = db.scalar(
                select(SourceSystem).where(SourceSystem.code == SOURCE_CODE)
            )
            customer = db.scalar(select(Domain).where(Domain.name == "Customer"))
            assert source is not None and customer is not None
            source.data_domain_id = customer.id
            db.flush()
            apply_source_default_assignments(db, source)
    return run_id


def snapshot(db: Session) -> tuple:
    # Include identities and user-managed fields, making preservation stronger than a row-count check.
    result = (
        tuple(
            db.execute(
                select(
                    Tag.id,
                    Tag.name,
                    Tag.slug,
                    Tag.description,
                    Tag.color,
                    Tag.is_active,
                ).order_by(Tag.id)
            ).all()
        ),
        tuple(
            db.execute(
                select(
                    TagAssignment.id,
                    TagAssignment.tag_id,
                    TagAssignment.entity_type,
                    TagAssignment.entity_id,
                    TagAssignment.assigned_by,
                ).order_by(TagAssignment.id)
            ).all()
        ),
    )
    db.rollback()
    return result


def test_complete_seeds_classify_all_types_with_valid_references(db: Session) -> None:
    # Natural-key resolution and existing transaction owners produce the complete declared demo plan.
    prepare(db)
    tags = list(db.scalars(select(Tag)))
    links = list(db.scalars(select(TagAssignment)))
    assert len(tags) == len(TAGS) == 18
    assert len(links) == 370
    assert len(
        {(link.tag_id, link.entity_type, link.entity_id) for link in links}
    ) == len(links)
    assert Counter(link.entity_type for link in links) == dict(
        data_product=22, use_case=42, glossary=18, business_term=112, data_asset=176
    )
    assert Counter(
        kind for kind, _ in {(link.entity_type, link.entity_id) for link in links}
    ) == dict(
        data_product=9, use_case=20, glossary=10, business_term=90, data_asset=114
    )
    from app.tags.targets import TARGET_MODELS

    for kind in TagEntityType:
        ids = {link.entity_id for link in links if link.entity_type == kind.value}
        assert ids <= set(db.scalars(select(TARGET_MODELS[kind].id)))
    assert all(link.assigned_by is None for link in links)
    used = {link.tag_id for link in links}
    assert {tag.slug for tag in tags if tag.id not in used} == {
        "real-time",
        "legacy",
        "under-review",
    }
    # Domain-owned reference outputs must not alter the Unity sample and its additional scan fixtures.
    assert (
        db.scalar(
            select(func.count())
            .select_from(Asset)
            .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .where(SourceSystem.code == SOURCE_CODE)
            # Inventory preservation includes retained scan fixtures that ordinary discovery hides.
            .execution_options(include_excluded_assets=True)
        )
        == 378
    )


def test_running_existing_seeds_twice_keeps_identical_tag_ids_and_links(
    db: Session,
) -> None:
    # Idempotency includes attribution and stable identities, even across separate established seed phases.
    run_id = prepare(db)
    before = snapshot(db)
    seed_reference(db)
    technical = seed_technical(db)
    products = seed_products(db, SOURCE_CODE, run_id)
    assert (
        technical.tags
        == technical.tag_assignments
        == products.tags
        == products.tag_assignments
        == 0
    )
    assert snapshot(db) == before
    # A renamed/archived dependency must fail clearly without repairing user changes.
    from app.business_terms.models.term import BusinessTerm
    from app.glossaries.model import Glossary

    with db.begin():
        # The tag manifest targets the Customer Interaction concept, independently of country glossary namesakes.
        term = db.scalars(
            select(BusinessTerm)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                BusinessTerm.name == "Customer Consent",
                Glossary.name == "Customer Interaction",
            )
        ).one()
        term.archived = True
    before = snapshot(db)
    with (
        pytest.raises(RuntimeError, match="business_term.*Customer Consent"),
        db.begin(),
    ):
        seed_tags(db, BUSINESS_TYPES)
    assert snapshot(db) == before


def test_manual_definitions_edits_and_additional_links_are_preserved(
    db: Session,
) -> None:
    # User-authored vocabulary and custom assignments are never reconciled away by demo maintenance.
    run_id = prepare(db)
    with db.begin():
        tag = db.scalar(select(Tag).where(Tag.slug == "gdpr"))
        assert tag is not None
        tag.description, tag.color = "Manually reviewed privacy guidance", "#123456"
        tag.name = "GDPR reviewed"
        manual = Tag(
            name="Local classification",
            slug="local-classification",
            description="Manual record",
            color="#654321",
        )
        db.add(manual)
        db.flush()
        entity_id = db.scalars(select(Asset.id)).first()
        assert entity_id is not None
        db.add(
            TagAssignment(
                tag_id=manual.id, entity_type="data_asset", entity_id=entity_id
            )
        )
    before = snapshot(db)
    seed_technical(db)
    seed_products(db, SOURCE_CODE, run_id)
    assert snapshot(db) == before


def test_inactive_definitions_preserve_links_but_cannot_gain_new_assignments(
    db: Session,
) -> None:
    # Deactivation is user-managed and cannot be undone or bypassed by rerunning a seed.
    prepare(db)
    # All six target types must exist before requesting an all-types seed rerun.
    with db.begin():
        seed_cdes(db)
    with db.begin():
        tag = db.scalar(select(Tag).where(Tag.slug == "gdpr"))
        assert tag is not None
        tag.is_active = False
    with db.begin():
        assert seed_tags(db, tuple(TagEntityType)).assignments == 0
    with db.begin():
        link = db.scalars(
            select(TagAssignment).where(
                TagAssignment.tag_id == tag.id,
                TagAssignment.entity_type == "data_asset",
            )
        ).first()
        assert link is not None
        db.delete(link)
    before = snapshot(db)
    with pytest.raises(RuntimeError, match="inactive Tag"), db.begin():
        seed_tags(db, (TagEntityType.DATA_ASSET,))
    assert snapshot(db) == before


def test_missing_dependencies_are_explicit_and_do_not_stage_tags(db: Session) -> None:
    # Missing catalogue data must fail before vocabulary writes rather than silently reducing the demo coverage.
    with (
        pytest.raises(
            RuntimeError, match="Data Domain.*Run scripts.seed_reference_data"
        ),
        db.begin(),
    ):
        seed_tags(db, BUSINESS_TYPES)
    assert snapshot(db) == ((), ())
    with (
        pytest.raises(RuntimeError, match="data_asset.*Run its existing entity seed"),
        db.begin(),
    ):
        seed_tags(db, (TagEntityType.DATA_ASSET,))
    assert snapshot(db) == ((), ())


def test_tag_failure_rolls_back_the_entire_technical_seed(db: Session) -> None:
    # A late classification failure cannot commit a partially created technical hierarchy or Tag catalogue.
    original = assignment_repository.insert_assignment
    calls = 0

    def fail_late(session, assignment):
        # Fail after real writes to verify the outer seed transaction, not a preflight-only failure.
        nonlocal calls
        calls += 1
        if calls == 5:
            raise RuntimeError("Injected Tag failure")
        original(session, assignment)

    with (
        patch.object(assignment_repository, "insert_assignment", side_effect=fail_late),
        pytest.raises(RuntimeError, match="Injected Tag failure"),
    ):
        seed_technical(db)
    assert snapshot(db) == ((), ())
    assert db.scalar(select(func.count()).select_from(Asset)) == 0


def test_tag_failure_rolls_back_products_but_preserves_prior_seed_phases(
    db: Session,
) -> None:
    # Earlier vocabulary/technical phases are committed independently; product-phase Tags share product rollback.
    from app.data_products.model import DataProduct

    run_id = prepare(db, products=False)
    before = snapshot(db)
    # Other catalogue tests may leave Products; rollback must preserve those identities, not require an empty database.
    with db.begin():
        products_before = tuple(
            db.scalars(select(DataProduct.id).order_by(DataProduct.id))
        )
    with (
        patch.object(
            assignment_repository,
            "insert_assignment",
            side_effect=RuntimeError("Injected Tag failure"),
        ),
        pytest.raises(RuntimeError, match="Injected Tag failure"),
    ):
        seed_products(db, SOURCE_CODE, run_id)
    assert snapshot(db) == before
    assert (
        tuple(db.scalars(select(DataProduct.id).order_by(DataProduct.id)))
        == products_before
    )


def test_existing_case_variant_is_reused_and_split_identities_fail(db: Session) -> None:
    # Case-insensitive name reuse preserves manual identifiers and colors instead of duplicating global Tags.
    with db.begin():
        manual = Tag(
            name="gdpr",
            slug="privacy-reviewed",
            description="Manually maintained",
            color="#112233",
        )
        db.add(manual)
    seed_technical(db)
    before = snapshot(db)
    assert len(before[0]) == 18
    assert ("gdpr", "privacy-reviewed", "Manually maintained", "#112233") in {
        row[1:5] for row in before[0]
    }
    with db.begin():
        db.add(Tag(name="Separate privacy classification", slug="gdpr"))
    before = snapshot(db)
    with pytest.raises(RuntimeError, match="conflicting name/slug identities"):
        seed_technical(db)
    assert snapshot(db) == before
