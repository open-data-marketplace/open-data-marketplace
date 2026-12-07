"""Verify additive, contextual vertical linkage against real isolated PostgreSQL 8."""

from collections.abc import Iterator

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetType,
)
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.relationships.models.relationship import BusinessTermRelationship
from app.source_systems.model import SourceSystem
from scripts import seed_vertical_linkage as script
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_business_layer import seed as seed_business
from scripts.seed_dap_technical_assets import seed as seed_technical
from scripts.seed_logical_data_models import seed as seed_logical
from scripts.seed_reference_data import DOMAINS
from scripts.seed_reference_data import seed as seed_reference
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)

MAPPINGS = (
    BusinessObjectLogicalEntityMapping,
    BusinessAttributeLogicalAttributeMapping,
    LogicalEntityAssetMapping,
    LogicalAttributeAssetMapping,
)
PREREQUISITES = (
    BusinessTerm,
    BusinessTermRevision,
    BusinessTermRelationship,
    LogicalDataModel,
    LogicalEntity,
    LogicalAttribute,
    Asset,
    AssetRelationship,
    AssetAttributeValue,
    SourceSystem,
    BusinessTermAssetMapping,
)


@pytest.fixture(scope="module")
def catalogue(mysql_catalogue) -> Engine:
    # Use real prerequisite seed entrypoints, never fake substitute concepts or SQLite.
    isolated, _config = mysql_catalogue
    with Session(isolated) as db:
        seed_reference(db)
        seed_policy_administrator(db)
        seed_daps(db)
        seed_technical(db)
        seed_business(db)
        seed_logical(db)
    return isolated


@pytest.fixture
def db(catalogue: Engine) -> Iterator[Session]:
    # Each destructive scenario is rolled back without touching the application catalogue.
    with (
        catalogue.connect() as connection,
        connection.begin() as transaction,
        Session(bind=connection, join_transaction_mode="create_savepoint") as session,
    ):
        yield session
        transaction.rollback()


def _snapshot(db: Session) -> list[list[tuple[object, ...]]]:
    # Compare complete prerequisite rows, including ownership, revisions, metadata and timestamps.
    return [
        [tuple(row) for row in db.execute(select(model.__table__).order_by(model.id))]
        for model in PREREQUISITES
    ]


def _counts(db: Session) -> tuple[int, ...]:
    # Include pre-existing logical-to-physical assertions when checking rollback and idempotency.
    return tuple(db.scalar(select(func.count(model.id))) or 0 for model in MAPPINGS)


def test_complete_curated_chains_and_rerun_preserve_catalogue(db: Session) -> None:
    # Validate actual rows and their parent chains, not only the seed's own summary counters.
    before = _snapshot(db)
    db.commit()
    first = script.seed(db, allow_partial=True)
    assert first.minimum_met
    assert len(first.domains) == len(DOMAINS)
    for domain in first.domains:
        assert domain.object_mappings == domain.complete_objects == 6
        assert domain.attribute_mappings == domain.complete_attributes == 18
        assert domain.objects_with_three_attribute_chains == 6
        assert not domain.gaps
    assert _snapshot(db) == before
    counts = _counts(db)
    assert counts[:2] == (6 * len(DOMAINS), 18 * len(DOMAINS))
    objects = list(db.scalars(select(BusinessObjectLogicalEntityMapping)))
    attributes = list(db.scalars(select(BusinessAttributeLogicalAttributeMapping)))
    for mapping in objects:
        term = db.get(BusinessTerm, mapping.business_term_id)
        assert term is not None and term.kind == "business_object"
    for mapping in attributes:
        term = db.get(BusinessTerm, mapping.business_term_id)
        attribute = db.get(LogicalAttribute, mapping.logical_attribute_id)
        assert term is not None and term.kind == "business_attribute"
        assert attribute is not None
        parent_ids = db.scalars(
            select(BusinessTermRelationship.object_term_id).where(
                BusinessTermRelationship.subject_term_id == term.id,
                BusinessTermRelationship.state == "published",
            )
        ).all()
        assert any(
            m.business_term_id in parent_ids
            and m.logical_entity_id == attribute.logical_entity_id
            for m in objects
        )
    for model, expected_type in (
        (LogicalEntityAssetMapping, "table"),
        (LogicalAttributeAssetMapping, "column"),
    ):
        assert set(
            db.scalars(
                select(AssetType.code)
                .join(Asset, Asset.asset_type_id == AssetType.id)
                .join(model, model.asset_id == Asset.id)
            )
        ) == {expected_type}
    for mapping in db.scalars(select(LogicalAttributeAssetMapping)):
        attribute = db.get(LogicalAttribute, mapping.logical_attribute_id)
        assert attribute is not None
        tables = set(
            db.scalars(
                select(LogicalEntityAssetMapping.asset_id).where(
                    LogicalEntityAssetMapping.logical_entity_id
                    == attribute.logical_entity_id,
                )
            )
        )
        parents = set(
            db.scalars(
                select(AssetRelationship.source_asset_id).where(
                    AssetRelationship.target_asset_id == mapping.asset_id,
                )
            )
        )
        assert tables & parents
    db.commit()
    second = script.seed(db, allow_partial=True)
    assert not any(second.mappings_created.values())
    assert first.domains == second.domains
    assert _counts(db) == counts
    assert _snapshot(db) == before
    script.validate_coverage(second)


def test_strict_minimum_failure_rolls_back_all_domains(
    db: Session, monkeypatch
) -> None:
    # A deficient final domain cannot leave earlier business or physical mappings committed.
    monkeypatch.setattr(
        script,
        "VERTICAL_LINKS",
        tuple(link for link in script.VERTICAL_LINKS if link.domain_key != "hr"),
    )
    before = _counts(db)
    db.commit()
    with pytest.raises(script.CoverageError) as error:
        script.seed(db)
    assert len(error.value.result.domains) == len(DOMAINS)
    assert "Human Resources" in str(error.value)
    assert _counts(db) == before


def test_dry_run_rolls_back_valid_partial_plan(db: Session) -> None:
    # Preview executes the same resolution, validation and insertion path without persisting rows.
    before = _counts(db)
    db.commit()
    preview = script.seed(db, allow_partial=True, dry_run=True)
    assert preview.dry_run and preview.mappings_created["objects"] == 6 * len(DOMAINS)
    assert _counts(db) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "business_term"),
        ("archived", True),
        ("current", False),
    ],
)
def test_reclassified_or_ineligible_terms_abort(
    db: Session, field: str, value: str | bool
) -> None:
    # Do not silently link a renamed semantic level or an archived Business Object.
    term = db.scalars(
        select(BusinessTerm).where(BusinessTerm.name == "Customer Profile")
    ).one()
    setattr(term, field, value)
    db.commit()
    with pytest.raises(RuntimeError, match="Ineligible"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_missing_logical_prerequisite_aborts(db: Session) -> None:
    # Retired concepts are not restored or replaced to reach the quota.
    entity = db.scalars(
        select(LogicalEntity).where(LogicalEntity.code == "CUSTOMER")
    ).one()
    entity.status = "retired"
    db.commit()
    with pytest.raises(RuntimeError, match="Required Logical Entity missing"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_wrong_asset_level_is_not_an_optional_gap(db: Session) -> None:
    # A table identity pointing at a column must fail rather than produce a wrong-level mapping.
    table = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/customer_data/%/customer_segment"
            )
        )
    ).one()
    qualified_name = table.external_qualified_name
    table.external_qualified_name = (qualified_name or "") + "_moved"
    column_type_id = db.scalars(
        select(AssetType.id).where(AssetType.code == "column")
    ).one()
    db.add(
        Asset(
            name="wrong-level-segment",
            source_system_id=table.source_system_id,
            asset_type_id=column_type_id,
            external_qualified_name=qualified_name,
        )
    )
    db.commit()
    with pytest.raises(RuntimeError, match="Wrong Asset level"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_missing_containment_aborts(db: Session) -> None:
    # Qualified names alone do not prove a physical column belongs to the mapped table.
    column = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/customer_data/%/customer_segment/segment_code"
            )
        )
    ).one()
    db.execute(
        delete(AssetRelationship).where(AssetRelationship.target_asset_id == column.id)
    )
    db.commit()
    with pytest.raises(RuntimeError, match="containment"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_direct_mapping_conflict_is_preserved(db: Session) -> None:
    # Contradictory prior evidence is actionable and must never be silently overwritten.
    term = db.scalars(
        select(BusinessTerm).where(BusinessTerm.name == "Customer Profile")
    ).one()
    unrelated = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/finance_data/%/journal_entry"
            )
        )
    ).one()
    direct = BusinessTermAssetMapping(business_term_id=term.id, asset_id=unrelated.id)
    db.add(direct)
    db.commit()
    with pytest.raises(RuntimeError, match="Direct BusinessTermAssetMapping conflict"):
        script.seed(db, allow_partial=True)
    assert db.get(BusinessTermAssetMapping, direct.id) is not None
    assert _counts(db)[:2] == (0, 0)


def test_manual_retirement_conflict_is_preserved(db: Session) -> None:
    # Retirement is a steward decision, not an instruction to reactivate the seed pair.
    script.seed(db, allow_partial=True)
    mapping = db.scalars(select(BusinessObjectLogicalEntityMapping)).first()
    assert mapping is not None
    mapping.status = "retired"
    db.commit()
    with pytest.raises(RuntimeError, match="Mapping conflict"):
        script.seed(db, allow_partial=True)
    db.refresh(mapping)
    assert mapping.status == "retired"


def test_unrelated_manual_and_preexisting_physical_mappings_are_preserved(
    db: Session,
) -> None:
    # A steward's additional Party interpretation and all original physical pairs stay unchanged.
    term = db.scalars(
        select(BusinessTerm).where(BusinessTerm.name == "Customer Profile")
    ).one()
    party = db.scalars(select(LogicalEntity).where(LogicalEntity.code == "PARTY")).one()
    db.add(
        BusinessObjectLogicalEntityMapping(
            business_term_id=term.id,
            logical_entity_id=party.id,
            mapping_type="PARTIAL",
            status="active",
        )
    )
    db.flush()
    before = {
        model: db.execute(select(model.__table__).order_by(model.id)).all()
        for model in MAPPINGS
    }
    db.commit()
    result = script.seed(db, allow_partial=True)
    assert sum(d.object_mappings for d in result.domains) == 6 * len(DOMAINS)
    assert (
        db.scalar(select(func.count(BusinessObjectLogicalEntityMapping.id)))
        == 6 * len(DOMAINS) + 1
    )
    for model, rows in before.items():
        assert (
            db.execute(
                select(model.__table__)
                .where(model.id.in_([row.id for row in rows]))
                .order_by(model.id)
            ).all()
            == rows
        )


def test_mapping_deletion_does_not_delete_metadata(db: Session) -> None:
    # Mapping ownership never cascades backward to Business, Logical or physical endpoints.
    script.seed(db, allow_partial=True)
    before = _snapshot(db)
    for model in MAPPINGS:
        db.execute(delete(model))
    db.flush()
    assert _snapshot(db) == before


def test_missing_optional_column_is_reported_without_false_chain(db: Session) -> None:
    # An absent operational field leaves its Attribute chain incomplete and remains visible in diagnostics.
    column = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/customer_data/%/customer_segment/segment_code"
            )
        )
    ).one()
    column.external_qualified_name = (column.external_qualified_name or "") + "_missing"
    db.commit()
    result = script.seed(db, allow_partial=True)
    customer = next(d for d in result.domains if d.domain == "Customer")
    assert customer.attribute_mappings == 18
    assert customer.complete_attributes == 17
    architecture = next(d for d in result.architecture if d.domain_key == "customer")
    assert architecture.attributes.complete == 17
    assert any("CUSTOMER_SEGMENT_CODE" in gap for gap in customer.gaps)
    assert any(
        "missing column" in gap and "segment_code" in gap for gap in customer.gaps
    )


def test_incompatible_datatype_aborts(db: Session) -> None:
    # Governed codes cannot be implemented by a column recorded as a monetary decimal.
    column = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/customer_data/%/customer_segment/segment_code"
            )
        )
    ).one()
    value = db.scalars(
        select(AssetAttributeValue)
        .join(
            AssetAttributeType,
            AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
        )
        .where(
            AssetAttributeValue.asset_id == column.id,
            AssetAttributeType.code == "data_type",
        )
    ).one()
    value.value_string = "decimal"
    db.commit()
    with pytest.raises(RuntimeError, match="Incompatible or missing data types"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_ambiguous_qualified_identity_aborts(db: Session) -> None:
    # Distinct external IDs can share a qualified name; never choose the first such candidate.
    column = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/customer_data/%/customer_segment/segment_code"
            )
        )
    ).one()
    db.add(
        Asset(
            name=column.name,
            asset_type_id=column.asset_type_id,
            source_system_id=column.source_system_id,
            external_id="manually-curated-segment-column",
            external_qualified_name=column.external_qualified_name,
        )
    )
    db.commit()
    with pytest.raises(RuntimeError, match="Ambiguous physical Asset identity"):
        script.seed(db, allow_partial=True)
    assert _counts(db)[:2] == (0, 0)


def test_many_to_many_and_agreeing_direct_evidence_are_preserved(db: Session) -> None:
    # Shared Policy implementations include the original Life/Non-Life and country catalogs.
    term = db.scalars(
        select(BusinessTerm).where(BusinessTerm.name == "Non-Life Policy Reference")
    ).one()
    column = db.scalars(
        select(Asset).where(
            Asset.external_qualified_name.like(
                "unity_catalog://unity_catalog_domain_demo/nonlife_data/%/nonlife_policy/policy_reference"
            ),
        )
    ).one()
    direct = BusinessTermAssetMapping(business_term_id=term.id, asset_id=column.id)
    db.add(direct)
    db.commit()
    result = script.seed(db, allow_partial=True)
    # Sharing a Logical Entity does not broaden either domain's declared catalog scope.
    assert all(
        not domain.cross_source_system_implementations for domain in result.domains
    )
    expected_catalogs = {
        "life_data",
        "nonlife_data",
        "cz_data",
        "gr_data",
        "pl_data",
        "ro_data",
        "sk_data",
    }
    entity = db.scalars(
        select(LogicalEntity).where(LogicalEntity.code == "INSURANCE_POLICY")
    ).one()
    assert db.scalar(
        select(func.count(LogicalEntityAssetMapping.id)).where(
            LogicalEntityAssetMapping.logical_entity_id == entity.id,
        )
    ) == len(expected_catalogs)
    implementations = list(
        db.scalars(
            select(Asset)
            .join(
                LogicalEntityAssetMapping,
                LogicalEntityAssetMapping.asset_id == Asset.id,
            )
            .where(LogicalEntityAssetMapping.logical_entity_id == entity.id)
        )
    )
    assert len({asset.source_system_id for asset in implementations}) == 1
    assert len({asset.effective_domain_id for asset in implementations}) == len(
        expected_catalogs
    )
    assert {
        asset.external_qualified_name.split("/")[3]
        for asset in implementations
        if asset.external_qualified_name
    } == expected_catalogs
    attribute = db.scalars(
        select(LogicalAttribute).where(
            LogicalAttribute.logical_entity_id == entity.id,
            LogicalAttribute.code == "POLICY_NUMBER",
        )
    ).one()
    assert db.scalar(
        select(func.count(LogicalAttributeAssetMapping.id)).where(
            LogicalAttributeAssetMapping.logical_attribute_id == attribute.id,
        )
    ) == len(expected_catalogs)
    assert db.get(BusinessTermAssetMapping, direct.id) is not None
