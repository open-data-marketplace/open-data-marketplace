"""Domain indicator counts agree with their drilldowns and catalogue visibility."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.assets.model import Asset, AssetType
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_quality import service as quality_service
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.maturity import records, summary
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


def test_domain_indicators_visibility_distinct_links_and_empty_populations():
    """Only explicit mappings cover approved CDEs; cross-domain checks are valid evidence."""
    with SessionLocal() as db:
        identity = uuid4().hex
        admin = User(
            username=f"dm-{identity}",
            password="test-only",
            email=f"{identity}@example.test",
            role="admin",
        )
        guest = User(
            username=f"guest-{identity}",
            password="test-only",
            email=f"g-{identity}@example.test",
            role="guest",
        )
        db.add_all([admin, guest])
        db.flush()
        domain = Domain(
            name=f"Domain {identity}", description="", functional_owner_id=admin.id
        )
        other = Domain(
            name=f"Other {identity}", description="", functional_owner_id=admin.id
        )
        kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert kind is not None
        db.add_all([domain, other])
        db.flush()
        assert all(
            m.percentage is None and m.denominator == 0
            for m in summary(db, admin, domain.id).items
        )
        sources = [
            SourceSystem(
                code=f"{identity}_{i}",
                name=f"Source {i}",
                source_type="test",
                data_domain_id=scope,
            )
            for i, scope in enumerate([domain.id, other.id, None])
        ]
        db.add_all(sources)
        db.flush()
        assets = [
            Asset(
                name=f"Asset {i}",
                asset_type_id=kind.id,
                source_system_id=source.id,
                origin="manual",
                status="active",
                external_qualified_name=f"mysql://maturity/{identity}/{i}",
                metadata_json={
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            )
            for i, source in enumerate(sources)
        ]
        products = [
            DataProduct(
                name=f"Product {i}",
                definition="Declared domain maturity purpose",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=admin.id,
                domain_id=scope,
                certification_status=False,
                status="build",
            )
            for i, scope in enumerate([domain.id, domain.id, other.id])
        ]
        cases = [
            UseCase(
                name=f"Case {i}",
                description="",
                business_objective="",
                type="offensive",
                use_case_owner_id=admin.id,
                domain_id=scope,
                status="active",
            )
            for i, scope in enumerate([domain.id, domain.id, domain.id, other.id])
        ]
        glossary = Glossary(
            name=f"Terms {identity}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=admin.id,
            status="private",
        )
        db.add_all([*assets, *products, *cases, glossary])
        db.flush()
        # Multiple distinct consumers qualify once; duplicate associations are forbidden by the model.
        associations = [
            DataProductUseCase(data_product_id=products[0].id, use_case_id=case.id)
            for case in cases[:3]
        ]
        db.add_all(associations)
        db.flush()
        with pytest.raises(IntegrityError), db.begin_nested():
            db.add(
                DataProductUseCase(
                    data_product_id=products[0].id, use_case_id=cases[0].id
                )
            )
            db.flush()
        # Qualitative narrative and quantitative zero values are valid; placeholders remain a gap.
        for i, case in enumerate(cases[:3]):
            db.add(
                BusinessValue(
                    use_case_id=case.id,
                    name=["Better decisions", "Save time", "tbd"][i],
                    value_type="QUANTITATIVE" if i == 1 else "QUALITATIVE",
                    category="OTHER",
                    frequency="ONE_OFF",
                    impact="MEDIUM",
                    source="MANUAL",
                    estimated_value=0 if i == 1 else None,
                    unit="hours" if i == 1 else None,
                )
            )
        terms = [
            BusinessTerm(
                glossary_id=glossary.id,
                business_term_owner_id=admin.id,
                name=f"Term {i}",
                definition="",
                current=True,
                archived=False,
                status="draft",
            )
            for i in range(3)
        ]
        db.add_all(terms)
        db.flush()
        for term in terms:
            revision = BusinessTermRevision(
                business_term_id=term.id,
                revision_number=1,
                name=term.name,
                definition="",
                state="published",
                created_by_id=admin.id,
                published_by_id=admin.id,
                published_at=datetime.now(),
            )
            db.add(revision)
            db.flush()
            term.published_revision_id = revision.id
            term.status = "published"
            db.add(
                DataProductBusinessTerm(
                    data_product_id=products[0].id,
                    business_term_id=term.id,
                    state="published",
                    introduced_revision_id=revision.id,
                    created_by_user_id=admin.id,
                    updated_by_user_id=admin.id,
                )
            )
            db.add(
                CriticalDataElement(
                    business_term_id=term.id,
                    data_domain_id=domain.id,
                    criticality=Criticality.HIGH,
                    justification="Coverage",
                    status=CDEStatus.APPROVED,
                    approved_by=admin.id,
                    approved_at=datetime.now(),
                    created_by=admin.id,
                )
            )

        # Product publication uses its own domain output; explicit Term mappings below still span domains.
        for asset in assets[:1]:
            db.add(DataProductAsset(data_product_id=products[0].id, asset_id=asset.id))
        db.add_all(
            [
                DataQualityCheck(
                    asset_id=assets[0].id, name="Direct inactive", status="inactive"
                ),
                DataQualityCheck(
                    asset_id=assets[1].id, name="Foreign active", status="active"
                ),
                DataQualityCheck(
                    asset_id=assets[2].id, name="Shared active", status="active"
                ),
            ]
        )
        db.flush()
        for product in products:
            publish_fixture(db, product, actor=admin)
        result = {m.key: m for m in summary(db, admin, domain.id).items}
        assert (
            result["product_reuse"].numerator,
            result["product_reuse"].denominator,
        ) == (1, 2)
        assert (
            result["missing_business_value"].numerator,
            result["missing_business_value"].denominator,
        ) == (1, 3)
        assert result["cde_coverage"].numerator == 0
        # Published Product–Term links alone cannot assert that an Asset implements a Term.
        db.add_all(
            [
                BusinessTermAssetMapping(
                    business_term_id=terms[0].id, asset_id=assets[0].id
                ),
                BusinessTermAssetMapping(
                    business_term_id=terms[0].id, asset_id=assets[1].id
                ),
                BusinessTermAssetMapping(
                    business_term_id=terms[1].id, asset_id=assets[1].id
                ),
                BusinessTermAssetMapping(
                    business_term_id=terms[2].id, asset_id=assets[2].id
                ),
            ]
        )
        db.flush()
        # One checked Asset among two mappings qualifies the headline but remains partial.
        partial = next(
            m for m in summary(db, admin, domain.id).items if m.key == "cde_coverage"
        )
        assert (partial.numerator, partial.denominator) == (3, 3)
        # Multiple direct checks do not multiply the number of covered CDEs.
        db.add_all(
            [
                DataQualityCheck(
                    asset_id=assets[0].id, name=f"Direct {i}", status="active"
                )
                for i in range(2)
            ]
        )
        db.flush()
        metrics = summary(db, admin, domain.id).items
        covered = next(m for m in metrics if m.key == "cde_coverage")
        assert (covered.numerator, covered.denominator, covered.percentage) == (
            3,
            3,
            100,
        )
        for metric in metrics:
            page = records(db, admin, domain.id, metric.key, 0, 1)
            assert page.total == metric.numerator
            assert len(page.items) <= 1
        # Private glossary membership is enforced for both counts and record pages.
        hidden = next(
            m for m in summary(db, guest, domain.id).items if m.key == "cde_coverage"
        )
        assert hidden.denominator == 0
        assert records(db, guest, domain.id, "cde_coverage", 0, 10).total == 0
        with pytest.raises(HTTPException) as missing:
            summary(db, guest, 2_147_483_647)
        assert missing.value.status_code == 404
        # The shared v1 population excludes proposed designations and retired Use Cases.
        unlinked = BusinessTerm(
            glossary_id=glossary.id,
            business_term_owner_id=admin.id,
            name="Unlinked critical element",
            definition="",
            current=True,
            archived=False,
            status="draft",
        )
        db.add(unlinked)
        db.flush()
        db.add(
            CriticalDataElement(
                business_term_id=unlinked.id,
                data_domain_id=domain.id,
                criticality=Criticality.HIGH,
                justification="Proposed coverage",
                status=CDEStatus.PROPOSED,
                created_by=admin.id,
            )
        )
        db.add(
            UseCase(
                name="Retired without value",
                description="",
                business_objective="",
                type="offensive",
                use_case_owner_id=admin.id,
                domain_id=domain.id,
                status="retired",
            )
        )
        db.flush()
        all_metrics = {m.key: m for m in summary(db, admin, domain.id).items}
        assert (
            all_metrics["cde_coverage"].numerator,
            all_metrics["cde_coverage"].denominator,
        ) == (3, 3)
        assert (
            all_metrics["missing_business_value"].numerator,
            all_metrics["missing_business_value"].denominator,
        ) == (1, 3)
        # Configured checks without current evidence do not make physical Assets monitored.
        rollup = quality_service.read_domain_quality_overview(
            db, search=domain.name
        ).items[0]
        # Both published outputs and their physical Columns belong to this Data Domain.
        assert (rollup.total_assets, rollup.monitored_assets) == (4, 0)
        current_check = db.scalar(
            select(DataQualityCheck)
            .where(
                DataQualityCheck.asset_id == assets[0].id,
                DataQualityCheck.status == "active",
            )
            .limit(1)
        )
        assert current_check is not None
        now = datetime.now(UTC).replace(tzinfo=None)
        run = DataQualityExecution(
            execution_status="completed", started_at=now, completed_at=now
        )
        db.add(run)
        db.flush()
        result = DataQualityResult(
            check_id=current_check.id,
            execution_id=run.id,
            outcome="pass",
            record_status="current",
            executed_at=now,
        )
        db.add(result)
        db.flush()
        rollup = quality_service.read_domain_quality_overview(
            db, search=domain.name
        ).items[0]
        assert (rollup.total_assets, rollup.monitored_assets) == (4, 1)
        # The same authoritative check score is exposed without treating coverage as quality.
        checks_page = quality_service.list_checks(db, asset_id=assets[0].id)
        assert (
            next(row for row in checks_page.items if row.id == current_check.id).score
            == 100
        )
        result.record_status = "archived"
        db.flush()
        archived_rollup = quality_service.read_domain_quality_overview(
            db, search=domain.name
        ).items[0]
        assert archived_rollup.monitored_assets == 0
        persisted = db.get(DataQualityResult, result.id)
        assert persisted is not None and persisted.record_status == "archived"
        guest.is_disabled = True
        with pytest.raises(HTTPException) as disabled:
            summary(db, guest, domain.id)
        assert disabled.value.status_code == 401
