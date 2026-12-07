"""Exercise the actual AMLR portfolio and publication/mapping contracts on PostgreSQL."""

import json
import sys
from collections import Counter
from collections.abc import Generator
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.history_service import finalize_history_unit, stage_existing
from app.assets.ownership_service import resolve_ownership
from app.business_terms import catalogue_service, reference_service
from app.business_terms import service as term_service
from app.business_terms.explorer import read_asset_explorer, read_business_linkage
from app.business_terms.router import read_business_term
from app.business_terms.schemas import BusinessTermCreate
from app.core.database import model_registry as m
from app.core.database.session import SessionLocal, engine
from app.discovery.catalogue import PublicCatalogue
from app.discovery.router import asset as public_asset
from scripts import seed_amlr
from scripts.demo_architecture_coverage import calculate_domain_coverage
from scripts.reference_amlr import (
    ADOPTIONS,
    ATTRIBUTES,
    CONCEPTS,
    IMPLEMENTATION_KEYS,
    LOCALIZATIONS,
    OBJECTS,
    coverage,
)
from scripts.seed_reference_data import seed as seed_reference
from scripts.seed_vertical_linkage import _assert_data_type

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        SessionLocal(
            bind=connection,
            join_transaction_mode="create_savepoint",
        ) as session,
    ):
        seed_reference(session)
        try:
            yield session
        finally:
            transaction.rollback()


def _snapshot(db: Session) -> dict[str, dict[int, tuple[object, ...]]]:
    # Materialise values so later ORM mutations cannot rewrite the baseline being compared.
    return {
        model.__tablename__: {
            row.id: tuple(row) for row in db.execute(select(model.__table__))
        }
        for model in (
            m.BusinessTerm,
            m.BusinessTermRevision,
            m.BusinessTermRevisionProperty,
            m.BusinessTermRelationship,
            m.Glossary,
            m.LogicalDataModel,
            m.LogicalDataType,
            m.LogicalEntity,
            m.LogicalAttribute,
            m.SourceSystem,
            m.Asset,
            m.AssetRelationship,
            m.BusinessObjectLogicalEntityMapping,
            m.BusinessAttributeLogicalAttributeMapping,
            m.LogicalEntityAssetMapping,
            m.LogicalAttributeAssetMapping,
        )
    }


def test_source_curated_seed_is_thin_traceable_atomic_and_repeatable(
    db: Session,
) -> None:
    before = _snapshot(db)
    db.commit()
    preview = seed_amlr.seed(db, dry_run=True)
    assert preview.concepts_created >= 47 and preview.references_created >= 70
    assert _snapshot(db) == before
    db.commit()
    result = seed_amlr.seed(db)
    # Every seeded assignment must be usable by Asset details and the maturity overview.
    seeded_assets = list(
        db.scalars(
            select(m.Asset).where(
                m.Asset.source_system_id.in_([c.source_id for c in result.countries])
            )
        )
    )
    assert seeded_assets
    for asset in seeded_assets:
        assert asset.data_owner_id is not None
        assert asset.data_owner_since is not None
        ownership = resolve_ownership(asset, db)
        assert ownership.effective is not None
        assert ownership.effective.owner.id == asset.data_owner_id
    originals = {
        key: db.get_one(m.BusinessTerm, value)
        for key, value in result.native_ids.items()
    }
    actual_kinds = Counter(t.kind for t in originals.values())
    assert actual_kinds["business_object"] >= 12
    assert actual_kinds["business_attribute"] >= 35
    assert len(originals) == len(OBJECTS) + len(ATTRIBUTES)
    assert len(set(result.native_ids.values())) == len(originals)
    assert all(
        not t.is_imported and t.published_revision_id is not None
        for t in originals.values()
    )
    assert all(
        t.glossary_id == result.authoritative_collection_id for t in originals.values()
    )
    authoritative = db.get_one(m.Glossary, result.authoritative_collection_id)
    assert authoritative.is_collection
    assert db.get_one(m.Domain, authoritative.domain_id).name == "Customer"
    native_relationships = db.scalar(
        select(func.count())
        .select_from(m.BusinessTermRelationship)
        .where(
            m.BusinessTermRelationship.subject_term_id.in_(result.native_ids.values()),
            m.BusinessTermRelationship.state == "published",
        )
    )
    assert native_relationships is not None and native_relationships >= 18

    references = list(
        db.scalars(
            select(m.BusinessTerm).where(
                m.BusinessTerm.glossary_id.in_(
                    [c.collection_id for c in result.countries]
                )
            )
        )
    )
    ids = {r.id for r in references}
    assert len(references) >= 70
    assert len(
        {(r.glossary_id, r.referenced_business_concept_id) for r in references}
    ) == len(references)
    assert all(
        r.referenced_business_concept_id in result.native_ids.values()
        for r in references
    )
    assert all(
        r._name is None
        and r._definition is None
        and r._status is None
        and r._business_term_owner_id is None
        for r in references
    )
    contexts = list(
        db.scalars(
            select(m.BusinessTermRevision).where(
                m.BusinessTermRevision.business_term_id.in_(ids)
            )
        )
    )
    assert contexts and all(r._name is None and r._definition is None for r in contexts)
    assert (
        db.scalar(
            select(func.count())
            .select_from(m.BusinessTermRevisionProperty)
            .where(
                m.BusinessTermRevisionProperty.revision_id.in_(
                    [r.id for r in contexts]
                ),
            )
        )
        == 0
    )
    assert sum(bool(r.reference_definition) for r in references) >= 20
    assert sum(not r.reference_definition for r in references) >= 6
    assert all(t.definition == CONCEPTS[k].definition for k, t in originals.items())
    reuse = Counter(r.referenced_business_concept_id for r in references)
    assert (
        sum(
            reuse[t.id] == 8
            for t in originals.values()
            if t.kind == "business_attribute"
        )
        >= 5
    )
    assert reuse[originals["registration_number"].id] == 5
    assert reuse[originals["post_box"].id] == 3
    assert reuse[originals["source_of_funds_category"].id] == 1
    assert reuse[originals["city"].id] == 0

    object_mappings = list(
        db.scalars(
            select(m.BusinessObjectLogicalEntityMapping).where(
                m.BusinessObjectLogicalEntityMapping.business_term_id.in_(ids)
            )
        )
    )
    attribute_mappings = list(
        db.scalars(
            select(m.BusinessAttributeLogicalAttributeMapping).where(
                m.BusinessAttributeLogicalAttributeMapping.business_term_id.in_(ids)
            )
        )
    )
    entity_assets = list(
        db.scalars(
            select(m.LogicalEntityAssetMapping).where(
                m.LogicalEntityAssetMapping.logical_entity_id.in_(
                    [x.logical_entity_id for x in object_mappings]
                )
            )
        )
    )
    attribute_assets = list(
        db.scalars(
            select(m.LogicalAttributeAssetMapping).where(
                m.LogicalAttributeAssetMapping.logical_attribute_id.in_(
                    [x.logical_attribute_id for x in attribute_mappings]
                )
            )
        )
    )
    assert len(object_mappings) >= 10 and len(attribute_mappings) >= 30
    assert len(entity_assets) >= 10 and len(attribute_assets) >= 30
    assert all(
        x.status == "active"
        for x in (
            *object_mappings,
            *attribute_mappings,
            *entity_assets,
            *attribute_assets,
        )
    )
    assert not db.scalar(
        select(m.BusinessObjectLogicalEntityMapping.id).where(
            m.BusinessObjectLogicalEntityMapping.business_term_id.in_(
                result.native_ids.values()
            )
        )
    )
    assert not db.scalar(
        select(m.BusinessAttributeLogicalAttributeMapping.id).where(
            m.BusinessAttributeLogicalAttributeMapping.business_term_id.in_(
                result.native_ids.values()
            )
        )
    )
    object_paths = {
        (b.business_term_id, b.logical_entity_id, a.asset_id)
        for b in object_mappings
        for a in entity_assets
        if b.logical_entity_id == a.logical_entity_id
    }
    attribute_paths = {
        (b.business_term_id, b.logical_attribute_id, a.asset_id)
        for b in attribute_mappings
        for a in attribute_assets
        if b.logical_attribute_id == a.logical_attribute_id
    }
    assert len(object_paths) >= 10 and len(attribute_paths) >= 30
    containment = set(
        db.execute(
            select(
                m.AssetRelationship.source_asset_id, m.AssetRelationship.target_asset_id
            )
        )
    )
    table_by_entity = {x.logical_entity_id: x.asset_id for x in entity_assets}
    for reference_id, logical_id, asset_id in attribute_paths:
        reference = db.get_one(m.BusinessTerm, reference_id)
        attribute = db.get_one(m.LogicalAttribute, logical_id)
        entity = db.get_one(m.LogicalEntity, attribute.logical_entity_id)
        model = db.get_one(m.LogicalDataModel, entity.logical_data_model_id)
        column = db.get_one(m.Asset, asset_id)
        _assert_data_type(db, attribute, column)
        data_type = db.get_one(m.LogicalDataType, attribute.logical_data_type_id)
        assert data_type.logical_data_model_id == model.id
        source = db.get_one(m.SourceSystem, column.source_system_id)
        assert (
            model.data_domain_id
            == source.data_domain_id
            == db.get_one(m.Glossary, reference.glossary_id).domain_id
        )
        assert db.get_one(m.AssetType, column.asset_type_id).code == "column"
        assert (table_by_entity[entity.id], column.id) in containment

    local_names: dict[str, set[str]] = {k: set() for k in IMPLEMENTATION_KEYS}
    for country in result.countries:
        domain = db.get_one(
            m.Domain, db.get_one(m.Glossary, country.collection_id).domain_id
        )
        source = db.get_one(m.SourceSystem, country.source_id)
        assert source.data_domain_id == domain.id
        assert source.connection is None
        code = source.code.removeprefix("amlr-")
        local = {
            k: next(
                r
                for r in references
                if r.glossary_id == country.collection_id
                and r.referenced_business_concept_id == originals[k].id
            )
            for k in ADOPTIONS[code]
        }
        assert len(local) == country.references and any(
            r.reference_definition for r in local.values()
        )
        for key, reference in local.items():
            expected = LOCALIZATIONS[code].get(key)
            assert reference.reference_definition == (
                expected["definition"] if expected else None
            )
            mapping = next(
                (x for x in attribute_mappings if x.business_term_id == reference.id),
                None,
            )
            if CONCEPTS[key].parent is not None:
                state = coverage(code, key)
                assert (mapping is None) == (state == "adopted_only")
                if mapping is not None:
                    attribute = db.get_one(
                        m.LogicalAttribute, mapping.logical_attribute_id
                    )
                    assert any(
                        x.logical_attribute_id == attribute.id for x in attribute_assets
                    ) == (state == "complete")
                    if key in local_names:
                        local_names[key].add(attribute.name)
        actor = db.get_one(m.User, source.application_owner_id)
        for key in ("customer", "national_identification_number"):
            graph = read_business_linkage(db, actor, local[key].id)
            assert graph.root.object_id == local[key].id
            assert graph.summary.logical_concepts >= 1
            assert graph.summary.physical_implementations >= 1
        given = read_business_linkage(db, actor, local["last_name"].id)
        assert (
            given.summary.logical_concepts == 1
            and given.summary.physical_implementations == 0
        )
        birthday = read_business_linkage(db, actor, local["date_of_birth"].id)
        assert (
            birthday.summary.logical_concepts == 0
            and birthday.summary.physical_implementations == 0
        )
        detail = read_business_term(
            local["national_identification_number"].id, Response(), db, actor
        )
        assert detail.authoritative_concept is not None
        assert (
            detail.authoritative_concept.definition
            == originals["national_identification_number"].definition
        )
        assert (
            detail.reference_definition
            == local["national_identification_number"].reference_definition
        )
        assert (
            detail.local_context is not None
            and detail.local_context.data_domain.id == domain.id
        )
        physical_id = next(
            asset_id
            for reference_id, _, asset_id in attribute_paths
            if reference_id == local["national_identification_number"].id
        )
        reverse = read_asset_explorer(db, actor, physical_id)
        assert any(
            n.lane == "business"
            and n.object_id == local["national_identification_number"].id
            for n in reverse.nodes
        )
    assert all(len(names) >= 3 for names in local_names.values())
    assert all(
        not any(invalid in entry["definition"] for invalid in ("#N/A", "TBD"))
        for values in LOCALIZATIONS.values()
        for entry in values.values()
    )
    actor = db.get_one(m.User, authoritative.glossary_owner_id)
    page = catalogue_service.list_page(
        db,
        actor,
        authoritative.id,
        q=None,
        archived=False,
        offset=0,
        limit=100,
        kinds=None,
        origins=None,
        statuses=None,
        owner_id=None,
        letter=None,
        sort="name-asc",
    )
    assert len(page.items) == len(originals)
    for item in page.items:
        assert item.virtual_reference_usage is not None
        assert item.virtual_reference_usage.collection_count == reuse[item.id]
    with db.begin_nested() as probe:
        # A manually added concept remains subject to the gate even inside a marked Collection.
        term_service.create_term(
            db,
            BusinessTermCreate(
                glossary_id=authoritative.id,
                name="Unmarked governance example",
                definition="An independent non-seed concept.",
                kind="business_object",
                status="published",
                business_term_owner_id=actor.id,
            ),
            actor,
            commit=False,
        )
        db.flush()
        reports = calculate_domain_coverage(db, exclude_amlr_demo=True)
        assert all(not report.violations for report in reports)
        scoped = next(r for r in reports if r.domain == "Customer")
        unscoped = next(
            r for r in calculate_domain_coverage(db) if r.domain == "Customer"
        )
        assert scoped.objects.total == 1 and scoped.attributes.total == 0
        assert unscoped.objects.total == len(
            OBJECTS
        ) + 1 and unscoped.attributes.total == len(ATTRIBUTES)
        probe.rollback()
    after = _snapshot(db)
    assert all(
        after[table][identifier] == values
        for table, rows in before.items()
        for identifier, values in rows.items()
    )
    db.commit()
    again = seed_amlr.seed(db)
    assert again.concepts_created == 0 and again.references_created == 0
    assert again.native_ids == result.native_ids and again.countries == result.countries
    assert _snapshot(db) == after

    # A rerun repairs legacy dates without replacing valid dates or a manually changed owner.
    legacy, reassigned = seeded_assets[:2]
    original_owner_id = legacy.data_owner_id
    replacement_owner = next(
        asset.data_owner_id
        for asset in seeded_assets
        if asset.data_owner_id != reassigned.data_owner_id
    )
    stage_existing(db, legacy)
    legacy.data_owner_since = None
    stage_existing(db, reassigned)
    reassigned.data_owner_id = replacement_owner
    reassigned.data_owner_since = None
    finalize_history_unit(db)
    db.commit()
    damaged = _snapshot(db)
    db.commit()
    seed_amlr.seed(db, dry_run=True)
    assert _snapshot(db) == damaged
    db.commit()
    seed_amlr.seed(db)
    assert legacy.data_owner_id == original_owner_id
    assert legacy.data_owner_since == legacy.created_at
    assert reassigned.data_owner_id == replacement_owner
    assert reassigned.data_owner_since is None
    assert all(
        asset.data_owner_since is not None
        for asset in seeded_assets
        if asset.id != reassigned.id
    )
    detail = public_asset(legacy.id, PublicCatalogue(db))
    assert detail.ownership.effective is not None
    assert detail.ownership.effective.owner.id == original_owner_id
    assert detail.ownership.effective.owner_since == legacy.created_at
    repaired = _snapshot(db)
    assert all(
        repaired[table][identifier] == values
        for table, rows in damaged.items()
        for identifier, values in rows.items()
        if table != "asset" or identifier != legacy.id
    )
    db.commit()
    seed_amlr.seed(db)
    assert _snapshot(db) == repaired
    evidence = (
        Path(__file__).resolve().parents[3]
        / "test-results/amlr-seed/integration-result.json"
    )
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        json.dumps(
            {
                **asdict(result),
                "native_relationships": native_relationships,
                "native_kinds": dict(actual_kinds),
                "object_paths": len(object_paths),
                "attribute_paths": len(attribute_paths),
                "business_attribute_mappings": len(attribute_mappings),
                "reuse": dict(reuse),
                "idempotency": "unchanged identities, values and revisions on second run",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    # Stewardship survives reruns, while retired mappings explicitly block automatic replacement.
    reference = next(r for r in references if r.reference_definition)
    local_collection = db.get_one(m.Glossary, reference.glossary_id)
    local_owner = db.get_one(m.User, local_collection.glossary_owner_id)
    reference_service.update_definition(
        db,
        reference.id,
        "Human-maintained local context.",
        local_owner,
        reference.row_version,
    )
    human = _snapshot(db)
    db.commit()
    seed_amlr.seed(db)
    assert _snapshot(db) == human
    object_mappings[0].status = "retired"
    db.commit()
    protected = _snapshot(db)
    db.commit()
    with pytest.raises(RuntimeError, match="Mapping conflict"):
        seed_amlr.seed(db)
    assert _snapshot(db) == protected


@pytest.mark.parametrize(
    ("arguments", "environment"),
    [
        ([], "DEVELOPMENT"),
        (["--database-name", "another", "--confirm"], "DEVELOPMENT"),
        (["--database-name", "amlr_test", "--confirm"], "PRODUCTION"),
    ],
)
def test_cli_refuses_unsafe_targets(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    environment: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["seed_amlr", *arguments])
    monkeypatch.setattr(seed_amlr, "application_environment", lambda: environment)
    monkeypatch.setattr(seed_amlr, "engine", Mock(url=Mock(database="amlr_test")))
    session = Mock()
    monkeypatch.setattr(seed_amlr, "SessionLocal", session)
    with pytest.raises(SystemExit):
        seed_amlr.main()
    session.assert_not_called()


def test_programmatic_seed_refuses_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seed_amlr, "application_environment", lambda: "PRODUCTION")
    session = Mock()
    with pytest.raises(RuntimeError, match="cannot run in production"):
        seed_amlr.seed(session)
    session.begin.assert_not_called()
