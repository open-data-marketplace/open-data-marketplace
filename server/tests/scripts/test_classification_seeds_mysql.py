"""Authoritative demo sequence and real confidentiality resolution on rollback-isolated PostgreSQL."""

from collections import Counter

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.audit.service import set_audit_actor
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import Classification
from app.classifications.model import ClassificationAssignment as Assignment
from app.classifications.schemas import TargetReference as Target
from app.classifications.service import ClassificationService
from app.core.database.session import engine
from app.data_products.model import DataProductAsset, DataProductBusinessTerm
from app.source_systems.model import SourceSystem
from app.tags.models import Tag, TagAssignment
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from scripts.reference_classifications import Decision, decisions
from scripts.seed_classifications import resolve_target, seed_classifications
from scripts.seed_critical_data_elements import seed_cdes
from scripts.seed_unity_catalog_demo import CATALOG_NAME, SOURCE_CODE
from tests.scripts.test_cde_seeds_mysql import administrator
from tests.scripts.test_tag_seeds_mysql import db as seed_db
from tests.scripts.test_tag_seeds_mysql import prepare

# Existing savepoint infrastructure preserves every other database and rolls back even committed seed phases.
db = seed_db
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)


def setup(db: Session) -> User:
    # Use the complete source seeds; the administrator belongs solely to isolated test authentication infrastructure.
    prepare(db)
    with db.begin():
        handle = administrator(db)
        seed_cdes(db, handle)
        actor = db.scalar(select(User).where(User.username == handle))
        assert actor is not None
    return actor


def asset(db: Session, schema: str, table: str, column: str | None = None) -> Target:
    # Test references use the same known source key as normal seed execution, never generated ID assumptions.
    identity = resolve_target(
        db,
        Decision(
            Kind.DATA_ASSET,
            (schema, table) if column else (schema,),
            column or table,
            "INTERNAL",
            "test source reference",
        ),
    )
    assert identity is not None
    return Target(target_type=Kind.DATA_ASSET, target_id=identity)


def test_full_sequence_integrity_preservation_and_idempotency(db: Session):
    # All direct rows carry genuine administrator attribution and retain manual/user-modified decisions on every rerun.
    actor = setup(db)
    with db.begin():
        levels_before = tuple(db.execute(select(*Classification.__table__.c)).all())
        first = seed_classifications(db, actor.username)
        assert (first.created, first.skipped, first.unavailable) == (50, 0, ())
        rows = list(db.scalars(select(Assignment)))
        assert len({(row.target_type, row.target_id) for row in rows}) == 50
        assert {row.created_by for row in rows} == {actor.id}
        assert Counter(row.target_type for row in rows) == {
            "DATA_ASSET": 22,
            "CRITICAL_DATA_ELEMENT": 12,
            "DATA_PRODUCT": 10,
            "TAG": 6,
        }
        for row in rows:
            ClassificationService(db, actor).require_targets(
                {Target(target_type=Kind(row.target_type), target_id=row.target_id)}
            )
        assert (db.scalar(select(func.count()).select_from(Asset)) or 0) > 22 * 5
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditRecord)
                .where(AuditRecord.object_type == "classification_assignments")
            )
            == 50
        )
        # A human changes a planned level and adds a separate decision outside this seed's plan.
        public_id = db.scalar(
            select(Classification.id).where(Classification.code == "PUBLIC")
        )
        assert public_id is not None
        rows[0].classification_id = public_id
        untouched = asset(db, "gold_marketing", "dim_campaign")
        db.add(
            Assignment(
                target_type=untouched.target_type.value,
                target_id=untouched.target_id,
                classification_id=rows[0].classification_id,
                created_by=actor.id,
            )
        )
        db.flush()
        before = tuple(
            db.execute(select(*Assignment.__table__.c).order_by(Assignment.id)).all()
        )
        second = seed_classifications(db, actor.username)
        assert (second.created, second.skipped, second.unavailable) == (0, 50, ())
        assert (
            tuple(
                db.execute(
                    select(*Assignment.__table__.c).order_by(Assignment.id)
                ).all()
            )
            == before
        )
        assert (
            tuple(db.execute(select(*Classification.__table__.c)).all())
            == levels_before
        )


def test_inheritance_and_batch_queries_follow_only_existing_seed_relationships(
    db: Session,
):
    # Confirm direct winners, inherited winners, multiple origins, inherited-only rows and truly unclassified metadata.
    actor = setup(db)
    with db.begin():
        seed_classifications(db, actor.username)
        service = ClassificationService(db, actor)
        customer = asset(db, "silver_crm", "customers")
        ordinary = asset(db, "silver_crm", "customers", "first_name")
        sensitive = asset(db, "silver_crm", "customers", "birth_date")
        calendar = asset(db, "gold_marketing", "dim_date", "day_name")
        # The catalog namespace has no incoming classification path and is not a database origin.
        root_id = db.scalar(
            select(Asset.id)
            .join(SourceSystem)
            .where(
                SourceSystem.code == SOURCE_CODE,
                Asset.external_qualified_name
                == qualified_name(SOURCE_CODE, CATALOG_NAME),
            )
        )
        assert root_id is not None
        unclassified = Target(target_type=Kind.DATA_ASSET, target_id=root_id)
        results = service.get_effective_classifications(
            [customer, ordinary, sensitive, calendar, unclassified]
        )
        assert [r.effective_classification.code for r in results] == [
            "CONFIDENTIAL",
            "CONFIDENTIAL",
            "HIGHLY_CONFIDENTIAL",
            "PUBLIC",
            "UNCLASSIFIED",
        ]
        assert results[0].direct_classification is not None
        assert results[0].direct_classification.code == "CONFIDENTIAL"
        assert results[1].direct_classification is None and results[1].is_inherited
        assert results[2].direct_classification is not None
        assert (
            results[2].direct_classification.code == "HIGHLY_CONFIDENTIAL"
            and not results[2].is_inherited
        )
        assert any(s.target_type == Kind.TAG for s in results[0].inherited_from)
        assert not any(
            s.target_type == Kind.DATA_PRODUCT for s in results[0].inherited_from
        )
        assert any(s.target_id == customer.target_id for s in results[1].inherited_from)
        assert len(results[1].inherited_from) >= 2
        # Product inheritance follows its domain-owned outputs, never unrelated Unity sample Assets.
        product_id = resolve_target(
            db,
            next(
                decision
                for decision in decisions()
                if decision.kind == Kind.DATA_PRODUCT
                and decision.name == "Customer Profile Data Product"
            ),
        )
        assert product_id is not None
        output_id = db.scalars(
            select(DataProductAsset.asset_id)
            .where(DataProductAsset.data_product_id == product_id)
            .order_by(DataProductAsset.asset_id)
        ).first()
        assert output_id is not None
        column_id = db.scalars(
            select(Asset.id)
            .join(AssetType)
            .join(
                AssetRelationship,
                AssetRelationship.target_asset_id == Asset.id,
            )
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id == output_id,
                AssetRelationshipType.code == "contains",
                AssetType.code == "column",
            )
            .order_by(Asset.id)
        ).first()
        assert column_id is not None
        output = Target(target_type=Kind.DATA_ASSET, target_id=output_id)
        output_column = Target(target_type=Kind.DATA_ASSET, target_id=column_id)
        inherited = service.get_effective_classification(output)
        assert inherited.effective_classification.code == "CONFIDENTIAL"
        assert any(
            source.target_type == Kind.DATA_PRODUCT
            for source in inherited.inherited_from
        )
        confidential_id = db.scalar(
            select(Classification.id).where(Classification.code == "CONFIDENTIAL")
        )
        assert confidential_id is not None
        set_audit_actor(db, actor)
        db.add(
            Assignment(
                target_type=Kind.DATA_ASSET.value,
                target_id=output_id,
                classification_id=confidential_id,
                created_by=actor.id,
            )
        )
        sensitive_tag = db.scalar(select(Tag).where(Tag.slug == "sensitive-data"))
        assert sensitive_tag is not None
        if (
            db.scalar(
                select(TagAssignment.id).where(
                    TagAssignment.tag_id == sensitive_tag.id,
                    TagAssignment.entity_type == "data_product",
                    TagAssignment.entity_id == product_id,
                )
            )
            is None
        ):
            set_audit_actor(db, actor)
            db.add(
                TagAssignment(
                    tag_id=sensitive_tag.id,
                    entity_type="data_product",
                    entity_id=product_id,
                    assigned_by=actor.id,
                )
            )
        db.flush()
        # Equal winning sources are shown together; a higher Product-Tag source suppresses lower sources in explanations.
        multiple = service.get_effective_classifications(
            [
                ordinary,
                asset(db, "silver_crm", "customer_addresses", "city"),
                output_column,
            ]
        )
        assert all(len(row.inherited_from) >= 2 for row in multiple[:2])
        assert multiple[2].effective_classification.code == "HIGHLY_CONFIDENTIAL"
        assert len(multiple[2].inherited_from) == 1
        assert multiple[2].inherited_from[0].target_type == Kind.TAG
        # The explicitly governed Product-Tag path must raise the table's direct confidentiality.
        operational = service.get_effective_classification(output)
        assert operational.direct_classification is not None
        assert operational.direct_classification.code == "CONFIDENTIAL"
        assert operational.effective_classification.code == "HIGHLY_CONFIDENTIAL"
        assert any(
            [node.target_type for node in origin.path]
            == [Kind.TAG, Kind.DATA_PRODUCT, Kind.DATA_ASSET]
            for origin in operational.inherited_from
        )
        # Honest source limitations are tested, rather than manufacturing a database or publishing draft mappings.
        assert (
            db.scalar(
                select(func.count())
                .select_from(Asset)
                .join(AssetType)
                .where(AssetType.code == "database")
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataProductBusinessTerm)
                .where(DataProductBusinessTerm.state == "published")
            )
            == 0
        )
        cde_decision = next(
            d
            for d in decisions()
            if d.kind == Kind.CRITICAL_DATA_ELEMENT and d.name == "Pension Entitlement"
        )
        cde_id = resolve_target(db, cde_decision)
        assert cde_id is not None
        cde = service.get_effective_classification(
            Target(target_type=Kind.CRITICAL_DATA_ELEMENT, target_id=cde_id)
        )
        assert cde.direct_classification is not None
        assert cde.direct_classification.code == "CONFIDENTIAL"
        assert cde.effective_classification.code == "HIGHLY_CONFIDENTIAL"
        assert any(s.target_type == Kind.TAG for s in cde.inherited_from)
        # Bulk frontiers should scale with graph depth/type, not one query per requested column.
        columns = [
            asset(db, "silver_crm", "customers", c)
            for c in ("first_name", "last_name", "birth_date", "customer_number")
        ]
        counts = []

        def count(*_args):
            # Count actual statements around only the resolution operation.
            counts.append(1)

        event.listen(db.connection(), "before_cursor_execute", count)
        try:
            service.get_effective_classifications(columns[:1])
            single = len(counts)
            counts.clear()
            bulk = service.get_effective_classifications(columns)
            assert len(counts) <= single + 2
            print(
                f"Classification resolver queries: one column={single}, four columns={len(counts)}"
            )
        finally:
            event.remove(db.connection(), "before_cursor_execute", count)
        assert len(bulk) == 4


def test_missing_dependencies_are_reported_without_inventing_records(db: Session):
    # Running early reports every unavailable target without creating any replacement metadata.
    from scripts.seed_reference_data import seed as reference

    reference(db)
    with db.begin():
        handle = administrator(db)
        result = seed_classifications(db, handle)
        assert result.created == 0 and len(result.unavailable) == 50
        assert all("Missing seeded" in message for message in result.unavailable)


def test_no_privilege_escalation_and_transaction_rollback(db: Session):
    # A role label from seed definitions cannot substitute for existing global administration, and failures stay atomic.
    actor = setup(db)
    with db.begin():
        guest = db.scalar(select(User).where(User.role == "guest"))
        assert guest is not None
        with pytest.raises(HTTPException) as error:
            seed_classifications(db, guest.username)
        assert error.value.status_code == 403
        with pytest.raises(RuntimeError, match="existing enabled administrator"):
            seed_classifications(db, "missing-operator")
    inserted = []

    def fail_second(_mapper, _connection, row):
        # Fail during a multi-row flush, after the first new decision has been sent to MySQL.
        inserted.append(row)
        if len(inserted) == 2:
            raise RuntimeError("simulated audit failure")

    event.listen(Assignment, "before_insert", fail_second)
    try:
        with pytest.raises(RuntimeError, match="simulated audit failure"):
            with db.begin():
                seed_classifications(db, actor.username)
    finally:
        event.remove(Assignment, "before_insert", fail_second)
    with db.begin():
        assert db.scalar(select(func.count()).select_from(Assignment)) == 0
        assert seed_classifications(db, actor.username).created == 50
