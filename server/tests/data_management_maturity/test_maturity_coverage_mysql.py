"""Configured coverage agrees across summary and bounded Asset evidence."""

from datetime import datetime
from typing import Literal, TypedDict
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.assets.model import Asset, AssetType
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_management_maturity.coverage import overview, parent_assets, records
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


class CoverageOptions(TypedDict):
    domain_ids: list[int]
    domain_scope: Literal["direct", "descendants"]
    include_enterprise_shared: bool
    include_unassigned: bool


def test_direct_active_check_coverage_and_parent_evidence() -> None:
    """Inactive and duplicate checks never change distinct Asset coverage counts."""
    with SessionLocal() as db:
        # Summary and evidence pages must measure the same consistent physical population.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        identity = uuid4().hex
        admin = User(
            username=f"coverage_{identity}",
            password="test-only-not-a-credential",
            email=f"coverage-{identity}@example.test",
            role="admin",
        )
        db.add(admin)
        db.flush()
        domain = Domain(
            name=f"Coverage {identity}", description="", functional_owner_id=admin.id
        )
        asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert asset_type is not None
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code=f"coverage_{identity}",
            name=f"Coverage source {identity}",
            source_type="test",
            data_domain_id=domain.id,
            is_active=False,
        )
        product = DataProduct(
            name=f"Coverage Product {identity}",
            definition="Declared coverage purpose",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=admin.id,
            domain_id=domain.id,
            certification_status=False,
            status="build",
        )
        db.add_all([source, product])
        db.flush()
        glossary = Glossary(
            name=f"Coverage glossary {identity}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=admin.id,
            status="private",
        )
        db.add(glossary)
        db.flush()
        term = BusinessTerm(
            glossary_id=glossary.id,
            business_term_owner_id=admin.id,
            name=f"Coverage term {identity}",
            definition="",
            current=True,
            archived=False,
            status="draft",
        )
        unmapped_term = BusinessTerm(
            glossary_id=glossary.id,
            business_term_owner_id=admin.id,
            name=f"Unmapped term {identity}",
            definition="",
            current=True,
            archived=False,
            status="draft",
        )
        db.add_all([term, unmapped_term])
        db.flush()
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            name=term.name,
            definition=term.definition,
            state="published",
            created_by_id=admin.id,
            published_by_id=admin.id,
            published_at=datetime.now(),
        )
        db.add(revision)
        db.flush()
        term.published_revision_id = revision.id
        term.status = "published"
        db.add_all(
            [
                DataProductBusinessTerm(
                    data_product_id=product.id,
                    business_term_id=term.id,
                    state="published",
                    introduced_revision_id=revision.id,
                    created_by_user_id=admin.id,
                    updated_by_user_id=admin.id,
                ),
                CriticalDataElement(
                    business_term_id=term.id,
                    data_domain_id=domain.id,
                    criticality=Criticality.HIGH,
                    justification="Coverage test",
                    status=CDEStatus.APPROVED,
                    approved_by=admin.id,
                    approved_at=datetime.now(),
                    created_by=admin.id,
                ),
                CriticalDataElement(
                    business_term_id=unmapped_term.id,
                    data_domain_id=domain.id,
                    criticality=Criticality.MEDIUM,
                    justification="Unmapped coverage test",
                    status=CDEStatus.APPROVED,
                    approved_by=admin.id,
                    approved_at=datetime.now(),
                    created_by=admin.id,
                ),
            ]
        )
        covered = Asset(
            asset_type_id=asset_type.id,
            source_system_id=source.id,
            name=f"covered_{identity}",
            status="active",
            origin="manual",
            external_qualified_name=f"mysql://coverage/{identity}/covered",
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        uncovered = Asset(
            asset_type_id=asset_type.id,
            source_system_id=source.id,
            name=f"uncovered_{identity}",
            status="active",
            origin="manual",
            external_qualified_name=f"mysql://coverage/{identity}/uncovered",
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        archived = Asset(
            asset_type_id=asset_type.id,
            source_system_id=source.id,
            name=f"archived_{identity}",
            status="archived",
            origin="manual",
        )
        db.add_all([covered, uncovered, archived])
        db.flush()
        db.add_all(
            [
                DataProductAsset(data_product_id=product.id, asset_id=covered.id),
                DataProductAsset(data_product_id=product.id, asset_id=uncovered.id),
                DataQualityCheck(
                    asset_id=covered.id, name="Active one", status="active"
                ),
                DataQualityCheck(
                    asset_id=covered.id, name="Active two", status="active"
                ),
                DataQualityCheck(
                    asset_id=uncovered.id, name="Inactive", status="inactive"
                ),
                DataQualityCheck(
                    asset_id=archived.id, name="Archived Asset", status="active"
                ),
            ]
        )
        db.flush()
        source.is_active = True
        db.flush()
        publish_fixture(db, product, actor=admin)
        source.is_active = False
        uncovered.status = "deprecated"
        db.flush()
        options = CoverageOptions(
            domain_ids=[domain.id],
            domain_scope="direct",
            include_enterprise_shared=False,
            include_unassigned=False,
        )
        result = overview(db, admin, **options)
        metrics = {metric.key: metric for metric in result.summary}
        assets = metrics["data_assets_without_active_checks"]
        # Both published Tables have physical Columns with no direct configured checks.
        assert (assets.numerator, assets.denominator, assets.fully_covered) == (3, 4, 1)
        cdes = metrics["approved_cdes_with_data_quality_coverage_gaps"]
        assert (
            cdes.numerator,
            cdes.denominator,
            cdes.partially_covered,
            cdes.unmapped,
        ) == (1, 1, 1, 1)
        for key in (
            "data_products_with_data_quality_coverage_gaps",
            "source_systems_with_data_quality_coverage_gaps",
        ):
            parent = metrics[key]
            assert (parent.numerator, parent.denominator, parent.partially_covered) == (
                1,
                1,
                1,
            )
        page = records(
            db,
            admin,
            "data_products_with_data_quality_coverage_gaps",
            **options,
            domain_id=None,
            bucket=None,
            classification="partially_covered",
            gaps_only=False,
            page=1,
            page_size=25,
        )
        assert page.total == 1
        assert (page.records[0].linked_assets, page.records[0].covered_assets) == (2, 1)
        evidence = parent_assets(
            db,
            admin,
            "data_products_with_data_quality_coverage_gaps",
            product.id,
            covered=False,
            page=1,
            page_size=25,
        )
        assert evidence.total == 1
        assert evidence.records[0].id == uncovered.id
        db.rollback()
