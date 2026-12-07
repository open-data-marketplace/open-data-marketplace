"""Verify typed relationship pages against rollback-only isolated PostgreSQL fixtures."""

import re
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.business_terms import asset_mapping_service
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.critical_data_elements.repository import related_asset_pairs
from app.data_management_maturity import metric_measurement as metrics
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.mcp import data_quality_insights as legacy
from app.mcp import service
from app.mcp.schemas import SearchCriticalDataElementsInput
from app.use_cases.model import UseCase
from app.users.model import User
from tests.data_management_maturity.test_maturity_advanced_mysql import _table

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test; run sequentially",
)


@pytest.fixture
def world():
    """Read schema readiness before inserting anything; never reset or migrate a database."""
    inspector = inspect(engine)
    models = (
        User,
        Domain,
        Glossary,
        BusinessTerm,
        DataProduct,
        UseCase,
        AssetType,
        Asset,
        DataProductUseCase,
        DataProductAsset,
        DataProductBusinessTerm,
    )
    for model in models:
        columns = {
            column["name"] for column in inspector.get_columns(model.__tablename__)
        }
        missing = set(model.__table__.columns.keys()) - columns
        if missing:
            pytest.skip(
                f"isolated PostgreSQL lacks {model.__tablename__} columns: {sorted(missing)}"
            )
    db = Session(engine)
    try:
        # Metric parity comparisons share one repeatable snapshot with their fixture records.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        token = uuid4().hex
        admin = User(
            username=token,
            password="unused",
            email=f"{token}@example.test",
            role="admin",
        )
        reader = User(
            username=token + "-reader",
            password="unused",
            email=f"{token}-reader@example.test",
            role="guest",
        )
        db.add_all([admin, reader])
        db.flush()
        domain = Domain(
            name=token, description="Synthetic scope", functional_owner_id=admin.id
        )
        asset_type = AssetType(code=token, name=token)
        db.add_all([domain, asset_type])
        db.flush()
        product = DataProduct(
            name=token,
            definition="Synthetic",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=admin.id,
            domain_id=domain.id,
            status="build",
            certification_status=False,
        )
        glossary = Glossary(
            name=token,
            description="Public",
            glossary_owner_id=admin.id,
            domain_id=domain.id,
            status="public",
        )
        db.add_all([product, glossary])
        db.flush()
        yield SimpleNamespace(
            db=db,
            admin=admin,
            reader=reader,
            domain=domain,
            product=product,
            glossary=glossary,
            asset_type=asset_type,
            token=token,
        )
    finally:
        db.rollback()
        db.close()


def term(world, name="Same", glossary=None):
    """Term identity is stable even when labels match."""
    result = BusinessTerm(
        name=name,
        definition="Definition",
        glossary_id=(glossary or world.glossary).id,
        business_term_owner_id=world.admin.id,
        status="published",
    )
    world.db.add(result)
    world.db.flush()
    return result


def link_term(world, linked):
    """Fixtures use real governed association keys without inventing inferred mappings."""
    world.db.add(
        DataProductBusinessTerm(
            data_product_id=world.product.id,
            business_term_id=linked.id,
            state="published",
            created_by_user_id=world.admin.id,
            updated_by_user_id=world.admin.id,
        )
    )
    world.db.flush()


def product_page(world, offset=0, actor=None):
    """All three arrays retain the existing Product response and separate page offsets."""
    return service.get_data_product(
        world.product.id,
        3,
        True,
        True,
        True,
        True,
        world.db,
        actor or world.admin,
        use_cases_offset=offset,
        business_terms_offset=offset,
        data_assets_offset=offset,
    )


@pytest.mark.parametrize("count", [0, 2, 3, 4])
def test_real_product_relationship_boundaries(world, count):
    """Database counts, visible rows and page metadata agree at every cap boundary."""
    for _index in range(count):
        case = UseCase(
            name="Same",
            description="",
            business_objective="",
            type="offensive",
            status="active",
            use_case_owner_id=world.admin.id,
            domain_id=world.domain.id,
        )
        asset = Asset(name="Same", asset_type_id=world.asset_type.id)
        world.db.add_all([case, asset])
        world.db.flush()
        world.db.add_all(
            [
                DataProductUseCase(
                    data_product_id=world.product.id, use_case_id=case.id
                ),
                DataProductAsset(data_product_id=world.product.id, asset_id=asset.id),
            ]
        )
        link_term(world, term(world))
    page = product_page(world)
    for field in ("linked_use_cases", "linked_business_terms", "linked_data_assets"):
        meta = getattr(page, field + "_meta")
        assert len(getattr(page, field)) == min(count, 3)
        assert meta.total == count and meta.has_more == (count > 3)
        assert meta.complete == (count <= 3)
        if count > 3:
            last = product_page(world, 3)
            ids = [item.id for item in getattr(page, field) + getattr(last, field)]
            assert len(ids) == len(set(ids)) == count


def test_real_hidden_term_does_not_consume_authorized_page_or_leak_count(world):
    """A hidden first association must neither starve later public links nor enter totals."""
    private = Glossary(
        name=world.token + "-private",
        description="Private",
        glossary_owner_id=world.admin.id,
        domain_id=world.domain.id,
        status="private",
    )
    world.db.add(private)
    world.db.flush()
    hidden = term(world, glossary=private)
    link_term(world, hidden)
    public = [term(world) for _ in range(4)]
    for row in public:
        link_term(world, row)
    first = product_page(world, actor=world.reader)
    last = product_page(world, 3, actor=world.reader)
    assert [
        item.id for item in first.linked_business_terms + last.linked_business_terms
    ] == [row.id for row in public]
    assert first.linked_business_terms_meta is not None
    assert first.linked_business_terms_meta.total == 4
    assert first.linked_business_terms_meta.inaccessible_records == "not_disclosed"
    assert hidden.id not in [
        item.id for item in first.linked_business_terms + last.linked_business_terms
    ]


def test_legacy_term_detail_does_not_request_mapping_expansion(world, monkeypatch):
    """Old ID-only clients still work without touching the optional mapping table."""
    linked = term(world)

    def expansion(*_args, **_kwargs):
        # Legacy requests must not depend on a newly available optional relationship.
        pytest.fail("Unrequested mappings were queried")

    monkeypatch.setattr(asset_mapping_service, "list_mapping_page", expansion)
    detail = service.get_business_term(linked.id, world.db, world.reader)
    assert detail.id == linked.id and detail.name == linked.name
    assert detail.mapped_assets == [] and detail.mapping_basis is None
    assert detail.mapped_assets_meta is not None
    assert detail.mapped_assets_meta.included is False
    assert detail.mapped_assets_meta.total is None


def test_real_cde_mapping_lifecycle_and_metric_parity(world):
    """Approved unmapped CDEs, partial coverage and archived mappings follow the same authoritative query."""
    inspector = inspect(engine)
    if not inspector.has_table("business_term_asset_mapping"):
        pytest.skip("isolated PostgreSQL lacks explicit Term-Asset mapping migration")
    fields = {
        column["name"] for column in inspector.get_columns("critical_data_elements")
    }
    if set(CriticalDataElement.__table__.columns.keys()) - fields:
        pytest.skip("isolated PostgreSQL CDE schema is stale")
    terms = [term(world, name=world.token + " same") for _ in range(5)]
    assets = [
        Asset(
            name=f"Asset {index}",
            asset_type_id=world.asset_type.id,
            status="archived" if index == 2 else "active",
        )
        for index in range(4)
    ]
    world.db.add_all(assets)
    world.db.flush()
    statuses = [
        CDEStatus.APPROVED,
        CDEStatus.APPROVED,
        CDEStatus.APPROVED,
        CDEStatus.PROPOSED,
        CDEStatus.RETIRED,
    ]
    cdes = []
    for selected, status in zip(terms, statuses, strict=True):
        cde = CriticalDataElement(
            business_term_id=selected.id,
            data_domain_id=world.domain.id,
            criticality=Criticality.HIGH,
            justification="Synthetic",
            status=status,
            created_by=world.admin.id,
            approved_by=world.admin.id if status == CDEStatus.APPROVED else None,
            approved_at=datetime.now() if status == CDEStatus.APPROVED else None,
            retired_by=world.admin.id if status == CDEStatus.RETIRED else None,
            retired_at=datetime.now() if status == CDEStatus.RETIRED else None,
        )
        cdes.append(cde)
        world.db.add(cde)
    for index in (0, 1, 2):
        world.db.add(
            BusinessTermAssetMapping(
                business_term_id=terms[0].id, asset_id=assets[index].id
            )
        )
    world.db.add(
        BusinessTermAssetMapping(business_term_id=terms[2].id, asset_id=assets[3].id)
    )
    for index in (0, 2):
        world.db.add(
            DataQualityCheck(
                asset_id=assets[index].id,
                name="Configured",
                check_type="validity",
                provider="manual",
                severity="low",
                weight=1,
                status="active",
            )
        )
    world.db.flush()
    result = metrics.measure(
        world.db,
        world.admin,
        "cde.configured_quality_coverage_pct",
        domain_ids=[world.domain.id],
        include_enterprise_shared=False,
        include_unassigned=False,
    )
    assert (result.numerator, result.denominator) == (1, 3)
    assert result.breakdowns == {"partial_coverage": 1, "unmapped": 1, "no_coverage": 1}
    page = metrics.list_metric_population(
        world.db, world.admin, result, population="denominator", limit=50
    )
    assert page.total == result.denominator
    assert {row.entity_id for row in page.records} == {row.id for row in cdes[:3]}
    mapped = asset_mapping_service.list_mapping_page(
        world.db, world.admin, terms[0].id, offset=0, limit=1
    )
    assert mapped.total == 2 and mapped.with_active_checks == 1
    assert mapped.items[0].asset_id != assets[2].id
    # The same CDE identities deliberately disagree under the distinct legacy Product-derived basis.
    link_term(world, terms[1])
    world.db.add(
        DataProductAsset(data_product_id=world.product.id, asset_id=assets[0].id)
    )
    world.db.flush()
    old_findings = legacy.get_cdes_without_quality_checks(
        world.db,
        world.admin,
        legacy.CDEWithoutChecksInput(data_domain_id=world.domain.id),
    )
    old_ids = {item.entity_id for item in old_findings.items}
    assert cdes[0].id in old_ids and cdes[1].id not in old_ids
    domain_result = metrics.measure_domain(
        world.db, world.admin, result.metric_id, world.domain.id
    )
    assert (domain_result.numerator, domain_result.denominator) == (
        result.numerator,
        result.denominator,
    )
    found = service.search_critical_data_elements(
        SearchCriticalDataElementsInput(query=world.token, limit=50),
        world.db,
        world.admin,
    )
    assert {item.business_term_id for item in found.items} == {row.id for row in terms}


@pytest.fixture
def coverage_sql():
    """Execute production SELECTs over literal CTEs without requiring the missing mapping table."""
    tables = [
        _table(
            "domain",
            "id,name,description,parent_domain_id,functional_owner_id,created_at,updated_at",
            [(1, "Claims", "Claims", None, 99, None, None)],
        ),
        _table(
            "business_term",
            "id,name,glossary_id,referenced_business_concept_id",
            [
                (101, "Same", 1, None),
                (102, "Same", 2, None),
                (103, "Same", 1, None),
                (104, "Same", 1, None),
                (105, "Same", 1, None),
            ],
        ),
        _table(
            "glossary",
            "id,domain_id,status,glossary_owner_id",
            [(1, 1, "public", 88), (2, 1, "private", 88)],
        ),
        _table(
            "user_domain_responsibility",
            "id,user_id,domain_id,role",
            [(1, 88, 1, "steward")],
        ),
        _table(
            "critical_data_elements",
            "id,business_term_id,data_domain_id,status",
            [
                (1, 101, 1, "APPROVED"),
                (2, 102, 1, "APPROVED"),
                (3, 103, 1, "APPROVED"),
                (4, 104, 1, "PROPOSED"),
                (5, 105, 1, "RETIRED"),
            ],
        ),
        _table(
            "asset",
            "id,name,display_name,status,scan_eligible,marketplace_retired_at",
            [
                # Coverage includes discoverable Assets while retaining archived-state exclusions.
                (11, "First", None, "active", 1, None),
                (12, "Second", None, "active", 1, None),
                (13, "Archived", None, "archived", 1, None),
                (14, "Unchecked", None, "active", 1, None),
                (15, "Parent", None, "active", 1, None),
            ],
        ),
        _table(
            "business_term_asset_mapping",
            "id,business_term_id,asset_id",
            [
                (1, 101, 11),
                (2, 101, 12),
                (3, 101, 13),
                (4, 103, 14),
                (5, 104, 11),
                (6, 105, 11),
            ],
        ),
        _table(
            "data_quality_check",
            "id,asset_id,status",
            [
                (1, 11, "active"),
                (2, 12, "inactive"),
                (3, 13, "active"),
                (4, 15, "active"),
            ],
        ),
        _table(
            "asset_relationship", "id,source_asset_id,target_asset_id", [(1, 15, 12)]
        ),
        _table("data_product", "id,status", [(1, "published")]),
        _table("data_product_asset", "id,data_product_id,asset_id", [(1, 1, 11)]),
        _table(
            "data_product_business_term",
            "id,data_product_id,business_term_id,state",
            [(1, 1, 102, "published")],
        ),
    ]
    fixtures = ", ".join(tables)

    def shadow(_connection, _cursor, statement, parameters, _context, _many):
        # Fixtures are developer-owned constants; user arguments remain SQLAlchemy bound parameters.
        if statement.lstrip().upper() == "SHOW TRANSACTION_ISOLATION":
            return statement, parameters
        assert re.match(r"(?i)^(SELECT|SET TRANSACTION)\b", statement.lstrip())
        if (
            statement.lstrip().upper().startswith("SET")
            or "transaction_isolation" in statement
        ):
            return statement, parameters
        return "WITH " + fixtures + " " + statement, parameters

    with engine.connect() as connection:
        event.listen(connection, "before_cursor_execute", shadow, retval=True)
        try:
            with Session(bind=connection) as db:
                db.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
                yield db
                db.rollback()
        finally:
            event.remove(connection, "before_cursor_execute", shadow)


def test_read_only_sql_coverage_mapping_and_exact_page_parity(
    coverage_sql, monkeypatch
):
    """Real MySQL evaluates lifecycle, null mappings, direct checks and exact denominator pages."""
    db = coverage_sql
    actor = User(id=99, role="admin", is_disabled=False)
    result = metrics.measure(
        db,
        actor,
        "cde.configured_quality_coverage_pct",
        domain_ids=[1],
        include_enterprise_shared=False,
        include_unassigned=False,
    )
    assert (result.numerator, result.denominator) == (1, 3)
    assert result.breakdowns == {"partial_coverage": 1, "unmapped": 1, "no_coverage": 1}
    pages = [
        metrics.list_metric_population(
            db, actor, result, population="denominator", offset=offset, limit=1
        )
        for offset in range(3)
    ]
    assert [page.records[0].entity_id for page in pages] == [1, 2, 3]
    assert [page.records[0].business_term_id for page in pages] == [101, 102, 103]
    assert [page.has_more for page in pages] == [True, True, False]
    numerator = metrics.list_metric_population(
        db, actor, result, population="numerator"
    )
    assert numerator.total == result.numerator and numerator.records[0].entity_id == 1
    # The identity/permission seam is mocked here; mapped-Asset/check queries execute on MySQL.
    monkeypatch.setattr(service.business_term_service, "readable_term", lambda *_: None)
    mapped = asset_mapping_service.list_mapping_page(db, actor, 101, offset=0, limit=50)
    assert mapped.total == 2 and mapped.with_active_checks == 1
    assert [(row.asset_id, row.has_active_check) for row in mapped.items] == [
        (11, True),
        (12, False),
    ]
    unmapped = asset_mapping_service.list_mapping_page(
        db, actor, 102, offset=0, limit=50
    )
    assert unmapped.total == 0 and unmapped.items == []
    # The same IDs have different relationships: Product-derived evidence is never an explicit mapping.
    legacy_pairs = {
        (row.term_id, row.asset_id) for row in db.execute(related_asset_pairs())
    }
    explicit_pairs = {
        (row.term_id, row.asset_id)
        for row in db.execute(asset_mapping_service.eligible_mapping_pairs())
    }
    assert (102, 11) in legacy_pairs and (102, 11) not in explicit_pairs
    assert (101, 11) in explicit_pairs and (101, 11) not in legacy_pairs


def test_read_only_sql_population_privacy_is_independent_of_aggregate(coverage_sql):
    """A central analytics grant cannot turn the private CDE's Term ID into a readable record."""
    db = coverage_sql
    actor = User(id=99, role="central_data_steward", is_disabled=False)
    result = metrics.measure(
        db,
        actor,
        "cde.configured_quality_coverage_pct",
        domain_ids=[1],
        include_enterprise_shared=False,
        include_unassigned=False,
    )
    page = metrics.list_metric_population(
        db, actor, result, population="denominator", limit=50
    )
    assert result.denominator == 3 and page.total == 2
    assert {row.entity_id for row in page.records} == {1, 3}
    assert page.authorization_filtered and page.metric_population_complete is None
