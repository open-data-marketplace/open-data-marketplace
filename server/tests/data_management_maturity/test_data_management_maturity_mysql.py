"""Verify maturity aggregates and batch ownership against isolated PostgreSQL."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.ownership_service import resolve_ownership
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_values.enums import (
    BusinessValueSource,
    Category,
    Frequency,
    Impact,
    ValueType,
)
from app.business_values.model import BusinessValue
from app.core.database.session import SessionLocal, engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_management_maturity.analysis import (
    explain_record,
    get_governance_context,
)
from app.data_management_maturity.service import get_overview, get_records
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_use_contracts.models.contract import DataUseContract
from app.data_use_contracts.models.data_product import DataUseContractDataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


def test_mysql_overview_and_batch_ownership_match_authoritative_resolver() -> None:
    """Exercise all evaluator families, cycle handling, and scoped record agreement."""
    with SessionLocal() as db:
        # Ownership and maturity queries must share the same consistent measurement snapshot.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        identity = uuid4().hex
        administrator = User(
            username=f"maturity_admin_{identity}",
            password="test-only-not-a-credential",
            email=f"{identity}@example.test",
            role="admin",
        )
        matching_owner = User(
            username=f"maturity_owner_{identity}",
            password="test-only-not-a-credential",
            email=f"owner-{identity}@example.test",
            role="guest",
        )
        other_owner = User(
            username=f"maturity_other_{identity}",
            password="test-only-not-a-credential",
            email=f"other-{identity}@example.test",
            role="guest",
            is_disabled=True,
        )
        db.add_all([administrator, matching_owner, other_owner])
        db.flush()

        domain = Domain(
            name=f"Maturity {identity}",
            description="",
            functional_owner_id=administrator.id,
        )
        cross_domain = Domain(
            name=f"Maturity consumer {identity}",
            description="",
            functional_owner_id=administrator.id,
        )
        asset_type = AssetType(
            code=f"maturity_{identity}", name=f"Maturity type {identity}"
        )
        db.add_all([domain, cross_domain, asset_type])
        db.flush()
        source = SourceSystem(
            code=f"maturity_{identity}",
            name=f"Maturity source {identity}",
            source_type="test",
            data_domain_id=domain.id,
            is_active=False,
        )
        glossary = Glossary(
            name=f"Private maturity {identity}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=administrator.id,
            status="private",
        )
        use_case = UseCase(
            name=f"Use Case {identity}",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=administrator.id,
            domain_id=domain.id,
            status="active",
        )
        described_use_case = UseCase(
            name=f"Described Use Case {identity}",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=administrator.id,
            domain_id=domain.id,
            status="active",
        )
        quantitative_use_case = UseCase(
            name=f"Quantitative Use Case {identity}",
            description="",
            business_objective="",
            type="defensive",
            use_case_owner_id=administrator.id,
            domain_id=domain.id,
            status="active",
        )
        placeholder_use_case = UseCase(
            name=f"Placeholder Use Case {identity}",
            description="",
            business_objective="",
            type="defensive",
            use_case_owner_id=administrator.id,
            domain_id=domain.id,
            status="active",
        )

        def product(name: str) -> DataProduct:
            return DataProduct(
                name=f"{name} {identity}",
                definition="Declared maturity fixture purpose",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=administrator.id,
                domain_id=domain.id,
                certification_status=False,
                status="build",
            )

        missing_product = product("No contract")
        covered_product = product("Current contract")
        date_ineligible_product = product("Future and expired contracts")
        rejected_product = product("Rejected contract")
        ineligible_product = product("Unpublished product")
        ineligible_product.status = "ideation"
        db.add_all(
            [
                source,
                glossary,
                use_case,
                described_use_case,
                quantitative_use_case,
                placeholder_use_case,
                missing_product,
                covered_product,
                date_ineligible_product,
                rejected_product,
                ineligible_product,
            ]
        )
        db.flush()

        for published_product in (
            missing_product,
            covered_product,
            date_ineligible_product,
            rejected_product,
        ):
            publish_fixture(db, published_product, actor=administrator)
            # Publication requires real outputs; keep those supporting fixtures compliant
            # so the explicit Asset scenarios below determine the missing-metadata KPIs.
            for output in db.scalars(
                select(Asset)
                .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
                .where(DataProductAsset.data_product_id == published_product.id)
            ):
                columns = list(
                    db.scalars(
                        select(Asset)
                        .join(
                            AssetRelationship,
                            AssetRelationship.target_asset_id == Asset.id,
                        )
                        .where(AssetRelationship.source_asset_id == output.id)
                    )
                )
                for physical_asset in (output, *columns):
                    physical_asset.description = (
                        "Documented output for a published maturity fixture"
                    )
                    physical_asset.data_owner_id = administrator.id
                    physical_asset.data_owner_since = datetime.now(UTC).replace(
                        tzinfo=None
                    )

        draft_term = BusinessTerm(
            glossary_id=glossary.id,
            business_term_owner_id=administrator.id,
            name=f"Draft term {identity}",
            definition="",
            current=True,
            archived=False,
            status="draft",
        )
        db.add(draft_term)
        db.flush()
        published_term = BusinessTerm(
            glossary_id=glossary.id,
            business_term_owner_id=administrator.id,
            name=f"Published term {identity}",
            definition="",
            current=True,
            archived=False,
            status="draft",
        )
        db.add(published_term)
        db.flush()
        published_revision = BusinessTermRevision(
            business_term_id=published_term.id,
            revision_number=1,
            name=published_term.name,
            definition=published_term.definition,
            state="published",
            created_by_id=administrator.id,
            published_by_id=administrator.id,
            published_at=datetime.now(),
        )
        db.add(published_revision)
        db.flush()
        published_term.published_revision_id = published_revision.id
        published_term.status = "published"
        db.add(
            DataProductBusinessTerm(
                data_product_id=covered_product.id,
                business_term_id=published_term.id,
                state="published",
                pending_retirement=True,
                introduced_revision_id=published_revision.id,
                created_by_user_id=administrator.id,
                updated_by_user_id=administrator.id,
            )
        )
        db.add(
            DataProductBusinessTerm(
                data_product_id=rejected_product.id,
                business_term_id=draft_term.id,
                state="draft",
                created_by_user_id=administrator.id,
                updated_by_user_id=administrator.id,
            )
        )
        db.add_all(
            [
                BusinessValue(
                    use_case_id=described_use_case.id,
                    name="Expected business value",
                    value_type=ValueType.QUALITATIVE,
                    category=Category.OTHER,
                    frequency=Frequency.ONE_OFF,
                    recurrence_period=None,
                    impact=Impact.MEDIUM,
                    description="A meaningful explanation of the expected benefit.",
                    source=BusinessValueSource.MANUAL,
                ),
                BusinessValue(
                    use_case_id=quantitative_use_case.id,
                    name="Avoid repeated processing",
                    value_type=ValueType.QUANTITATIVE,
                    category=Category.PRODUCTIVITY,
                    estimated_value=Decimal("0"),
                    unit="records",
                    frequency=Frequency.ONE_OFF,
                    recurrence_period=None,
                    impact=Impact.MEDIUM,
                    description=None,
                    source=BusinessValueSource.AI_GENERATED,
                ),
                BusinessValue(
                    use_case_id=placeholder_use_case.id,
                    name="tbd",
                    value_type=ValueType.QUALITATIVE,
                    category=Category.OTHER,
                    frequency=Frequency.ONE_OFF,
                    recurrence_period=None,
                    impact=Impact.MEDIUM,
                    description="\t\n",
                    source=BusinessValueSource.MANUAL,
                ),
            ]
        )
        db.add(
            DataProductUseCase(
                data_product_id=missing_product.id, use_case_id=use_case.id
            )
        )

        effective_date = datetime.now(UTC).date()

        def add_contract(
            target: DataProduct,
            status: Literal["approved", "rejected", "implemented"],
            start_date: date,
            end_date: date | None,
            consumer: UseCase = use_case,
        ) -> None:
            # Multiple requests for one Use Case still need valid, distinct Activity names.
            contract = DataUseContract(
                use_case_activity=UseCaseActivity(
                    use_case=consumer,
                    name=f"Contract scope {uuid4().hex}",
                    description="Use data in this scenario",
                ),
                purpose="Maturity integration coverage",
                justification="A scoped test fixture",
                start_date=start_date,
                end_date=end_date,
                status=status,
                requested_by_user_id=administrator.id,
            )
            db.add(contract)
            db.flush()
            db.add(
                DataUseContractDataProduct(
                    data_use_contract_id=contract.id,
                    data_product_id=target.id,
                    data_product_owner_id=administrator.id,
                    approval_status="approved",
                )
            )

        add_contract(
            covered_product,
            "implemented",
            effective_date,
            effective_date,
        )
        add_contract(
            covered_product,
            "approved",
            effective_date,
            None,
        )
        add_contract(
            date_ineligible_product,
            "approved",
            effective_date + timedelta(days=1),
            None,
        )
        add_contract(
            date_ineligible_product,
            "approved",
            effective_date - timedelta(days=3),
            effective_date - timedelta(days=1),
        )
        add_contract(
            rejected_product,
            "rejected",
            effective_date,
            None,
        )
        retired_consumer = UseCase(
            name=f"Retired consumer {identity}",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=administrator.id,
            domain_id=domain.id,
            status="retired",
        )
        db.add(retired_consumer)
        db.flush()
        add_contract(
            rejected_product,
            "implemented",
            effective_date,
            None,
            consumer=retired_consumer,
        )
        cross_domain_consumer = UseCase(
            name=f"Cross-domain consumer {identity}",
            description="",
            business_objective="",
            type="defensive",
            use_case_owner_id=administrator.id,
            domain_id=cross_domain.id,
            status="active",
        )
        db.add(cross_domain_consumer)
        db.flush()
        add_contract(
            covered_product,
            "approved",
            effective_date,
            None,
            consumer=cross_domain_consumer,
        )

        cde = CriticalDataElement(
            business_term_id=draft_term.id,
            data_domain_id=domain.id,
            criticality=Criticality.HIGH,
            justification="Independent approval lifecycle test",
            status=CDEStatus.APPROVED,
            approved_by=administrator.id,
            approved_at=datetime.now(),
            created_by=administrator.id,
        )
        # Separate term identities preserve the CDE's unique term/domain scope.
        retired_cde = CriticalDataElement(
            business_term_id=published_term.id,
            data_domain_id=domain.id,
            criticality=Criticality.MEDIUM,
            justification="Retired designation exclusion test",
            status=CDEStatus.RETIRED,
            retired_by=administrator.id,
            retired_at=datetime.now(),
            created_by=administrator.id,
        )
        db.add_all([cde, retired_cde])
        db.flush()

        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        )
        if contains is None:
            contains = AssetRelationshipType(code="contains", name="Contains")
            db.add(contains)
            db.flush()

        def asset(
            name: str, *, owner: User | None = None, description: str | None = "present"
        ):
            return Asset(
                asset_type_id=asset_type.id,
                source_system_id=source.id,
                name=f"{name}-{identity}",
                description=description,
                data_owner_id=owner.id if owner else None,
                data_owner_since=datetime.now() if owner else None,
                status="active",
                origin="manual",
            )

        root = asset("root", owner=matching_owner)
        inherited = asset("inherited", description="\t\n")
        direct = asset("direct", owner=other_owner)
        same_parent_a = asset("same-parent-a", owner=matching_owner)
        same_parent_b = asset("same-parent-b", owner=matching_owner)
        same_child = asset("same-child")
        conflict_parent_a = asset("conflict-parent-a", owner=matching_owner)
        conflict_parent_b = asset("conflict-parent-b", owner=other_owner)
        conflict_child = asset("conflict-child")
        cycle_a = asset("cycle-a")
        cycle_b = asset("cycle-b")
        ownerless = asset("ownerless")
        archived_parent = asset("archived-parent", owner=matching_owner)
        archived_parent.status = "archived"
        archived_child = asset("archived-child")
        assets = [
            root,
            inherited,
            direct,
            same_parent_a,
            same_parent_b,
            same_child,
            conflict_parent_a,
            conflict_parent_b,
            conflict_child,
            cycle_a,
            cycle_b,
            ownerless,
            archived_parent,
            archived_child,
        ]
        db.add_all(assets)
        db.flush()
        edge_pairs = [
            (root, inherited),
            (root, direct),
            (same_parent_a, same_child),
            (same_parent_b, same_child),
            (conflict_parent_a, conflict_child),
            (conflict_parent_b, conflict_child),
            (cycle_a, cycle_b),
            (cycle_b, cycle_a),
            (archived_parent, archived_child),
        ]
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains.id,
                    source_asset_id=parent.id,
                    target_asset_id=child.id,
                )
                for parent, child in edge_pairs
            ]
        )
        db.flush()

        overview = get_overview(
            db,
            administrator,
            domain_ids=[domain.id],
            # Keep this fixture's counts independent of retained shared/unassigned catalogue data.
            include_enterprise_shared=False,
            include_unassigned=False,
        )
        assert db.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        summary = {metric.kpi_key: metric for metric in overview.summary}
        assert summary["use_cases_without_meaningful_business_value"].numerator == 2
        assert summary["use_cases_without_meaningful_business_value"].denominator == 4
        assert summary["data_products_without_consuming_use_cases"].numerator == 3
        assert summary["data_products_without_consuming_use_cases"].denominator == 4
        assert summary["data_products_without_business_terms"].numerator == 3
        assert summary["data_products_without_business_terms"].denominator == 4
        assert summary["data_assets_without_description"].numerator == 1
        assert summary["data_assets_without_effective_data_owner"].numerator == 6
        assert summary["approved_cdes"].numerator == 1
        assert summary["approved_cdes"].denominator == 1
        assert all(
            metric.numerator <= metric.denominator for metric in overview.summary
        )

        # Recorded ownership stays visible, but disabled assignees cannot satisfy the KPI.
        expected_gaps = set()
        for row in assets:
            ownership = resolve_ownership(row, db)
            if row.status != "archived" and (
                ownership.effective is None
                or ownership.effective.owner.id == other_owner.id
            ):
                expected_gaps.add(row.id)
        assert expected_gaps == {
            direct.id,
            conflict_parent_b.id,
            conflict_child.id,
            cycle_a.id,
            cycle_b.id,
            ownerless.id,
        }
        numerator_page = get_records(
            db,
            administrator,
            "data_assets_without_effective_data_owner",
            population="numerator",
            domain_ids=[domain.id],
            page_size=100,
        )
        denominator_page = get_records(
            db,
            administrator,
            "data_assets_without_effective_data_owner",
            population="denominator",
            domain_ids=[domain.id],
            page_size=100,
        )
        assert {record.id for record in numerator_page.records} == expected_gaps
        assert numerator_page.metric == denominator_page.metric
        assert (
            numerator_page.total
            == summary["data_assets_without_effective_data_owner"].numerator
        )
        assert (
            denominator_page.total
            == summary["data_assets_without_effective_data_owner"].denominator
        )
        same_owner = resolve_ownership(same_child, db).effective
        assert same_owner is not None
        assert same_owner.asset_id == min(same_parent_a.id, same_parent_b.id)

        no_benefit = explain_record(
            db,
            administrator,
            "use_cases_without_meaningful_business_value",
            use_case.id,
        )
        compliant_benefit = explain_record(
            db,
            administrator,
            "use_cases_without_meaningful_business_value",
            described_use_case.id,
        )
        assert no_benefit.eligible and no_benefit.matches_numerator
        assert no_benefit.reasons[1].code == "no_business_values"
        retired_use_case_explanation = explain_record(
            db,
            administrator,
            "use_cases_without_meaningful_business_value",
            retired_consumer.id,
        )
        assert not retired_use_case_explanation.eligible
        assert retired_use_case_explanation.reasons[0].code == "use_case_not_active"
        assert compliant_benefit.eligible and not compliant_benefit.matches_numerator
        assert compliant_benefit.evidence[0].details["structurally_complete"] is True
        assert compliant_benefit.evidence[0].qualifies is True
        assert compliant_benefit.evidence[0].details["value_type"] == "QUALITATIVE"
        assert "description" not in compliant_benefit.evidence[0].details
        zero_estimate = explain_record(
            db,
            administrator,
            "use_cases_without_meaningful_business_value",
            quantitative_use_case.id,
        )
        assert zero_estimate.eligible and not zero_estimate.matches_numerator
        assert zero_estimate.evidence[0].details["estimated_value"] == 0.0
        assert zero_estimate.evidence[0].details["unit_informative"] is True

        missing_contract = explain_record(
            db,
            administrator,
            "data_products_without_consuming_use_cases",
            missing_product.id,
        )
        covered_contract = explain_record(
            db,
            administrator,
            "data_products_without_consuming_use_cases",
            covered_product.id,
            limit=1,
        )
        assert missing_contract.eligible and missing_contract.matches_numerator
        assert missing_contract.discovery_links[0].reason_code == (
            "discovery_link_not_contractual"
        )
        unpublished_product_explanation = explain_record(
            db,
            administrator,
            "data_products_without_consuming_use_cases",
            ineligible_product.id,
        )
        assert not unpublished_product_explanation.eligible
        assert (
            unpublished_product_explanation.reasons[0].code
            == "data_product_not_published"
        )
        assert covered_contract.eligible and not covered_contract.matches_numerator
        assert covered_contract.evidence_pagination.total == 3
        assert covered_contract.evidence_pagination.has_more
        cross_domain_evidence = explain_record(
            db,
            administrator,
            "data_products_without_consuming_use_cases",
            covered_product.id,
            offset=2,
            limit=1,
        )
        assert cross_domain_evidence.matches_numerator is False
        assert cross_domain_evidence.evidence[0].details["cross_domain"] is True
        assert (
            "Distinct qualifying contracted Use Case count: 2."
            in covered_contract.caveats
        )

        missing_terms = explain_record(
            db,
            administrator,
            "data_products_without_business_terms",
            missing_product.id,
        )
        covered_terms = explain_record(
            db,
            administrator,
            "data_products_without_business_terms",
            covered_product.id,
        )
        assert missing_terms.matches_numerator
        assert not covered_terms.matches_numerator
        assert covered_terms.evidence[0].details["pending_retirement"] is True

        missing_description = explain_record(
            db,
            administrator,
            "data_assets_without_description",
            inherited.id,
        )
        assert missing_description.matches_numerator
        assert missing_description.evidence[0].details["state"] == "empty_or_whitespace"
        archived_description = explain_record(
            db,
            administrator,
            "data_assets_without_description",
            archived_parent.id,
        )
        assert not archived_description.eligible
        assert archived_description.reasons[0].code == "asset_archived"

        conflicting_owner = explain_record(
            db,
            administrator,
            "data_assets_without_effective_data_owner",
            conflict_child.id,
        )
        assert conflicting_owner.matches_numerator
        assert len(conflicting_owner.evidence) == 2
        assert all(
            "inheritance_path" in item.details for item in conflicting_owner.evidence
        )

        # A disabled direct owner remains attributed; enabled ancestors never replace that assignment.
        disabled_owner = explain_record(
            db,
            administrator,
            "data_assets_without_effective_data_owner",
            direct.id,
        )
        assert disabled_owner.matches_numerator
        assert disabled_owner.reasons[-1].code == "disabled_owner_assignment"
        assert disabled_owner.evidence[0].qualifies is False
        assert disabled_owner.evidence[0].details["owner_id"] == other_owner.id
        assert disabled_owner.evidence[0].details["owner_is_disabled"] is True

        approved_designation = explain_record(
            db, administrator, "approved_cdes", cde.id
        )
        assert approved_designation.eligible and approved_designation.matches_numerator
        assert (
            approved_designation.evidence[0].details["approved_by"] == administrator.id
        )
        retired_designation = explain_record(
            db, administrator, "approved_cdes", retired_cde.id
        )
        assert not retired_designation.eligible
        assert (
            retired_designation.reasons[0].code == "cde_designation_status_ineligible"
        )
        cycle_explanation = explain_record(
            db,
            administrator,
            "data_assets_without_effective_data_owner",
            cycle_a.id,
        )
        assert cycle_explanation.matches_numerator
        assert cycle_explanation.evidence == []

        context = get_governance_context(
            db,
            administrator,
            "data_product",
            covered_product.id,
            sections=(
                "data_use_contracts",
                "consuming_use_cases",
                "discovery_use_cases",
                "business_terms",
                "assets",
            ),
            limit=10,
        )
        assert {section.name for section in context.sections} == {
            "data_use_contracts",
            "consuming_use_cases",
            "discovery_use_cases",
            "business_terms",
            "assets",
        }
        consumers = next(
            section
            for section in context.sections
            if section.name == "consuming_use_cases"
        )
        assert any(item.details["cross_domain_included"] for item in consumers.items)
        assert any(item.details["cross_domain"] is True for item in consumers.items)
        use_case_context = get_governance_context(
            db,
            administrator,
            "use_case",
            use_case.id,
            sections=("business_values", "data_use_contracts"),
            limit=10,
        )
        asset_context = get_governance_context(
            db,
            administrator,
            "data_asset",
            inherited.id,
            sections=("source_system", "attribution", "ownership", "containment"),
            limit=10,
        )
        cde_context = get_governance_context(
            db,
            administrator,
            "critical_data_element",
            cde.id,
            sections=("business_terms", "designation", "approval"),
            limit=10,
        )
        assert len(use_case_context.sections) == 2
        assert len(asset_context.sections) == 4
        assert len(cde_context.sections) == 3

        ownerless.data_owner_id = matching_owner.id
        ownerless.data_owner_since = None
        db.flush()
        with pytest.raises(HTTPException) as integrity_error:
            explain_record(
                db,
                administrator,
                "data_assets_without_effective_data_owner",
                ownerless.id,
            )
        assert integrity_error.value.status_code == 503
        db.rollback()


@pytest.mark.parametrize(
    ("contract_groups", "expected_qualifications", "expected_count"),
    [
        ((), (), 0),
        (((False, False), (False,)), (False, False), 0),
        (((False, True, False), (False, False)), (True, False), 1),
        (((True, True), (True,)), (True, True), 2),
        (((True, False), (True, True), (False, False)), (True, True, False), 2),
    ],
    ids=["no-contracts", "all-false", "mixed", "all-true", "mixed-first-true"],
)
def test_contract_consumers_count_use_cases_once_when_any_contract_qualifies(
    contract_groups: tuple[tuple[bool, ...], ...],
    expected_qualifications: tuple[bool, ...],
    expected_count: int,
) -> None:
    """Repeated contracts retain one consumer per Use Case and agree with explanations."""
    with SessionLocal() as db:
        # Publication and governance reads share the same consistent, rollback-only fixture.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        identity = uuid4().hex
        actor = User(
            username=f"contract_consumer_{identity}",
            password="test-only-not-a-credential",
            email=f"consumer-{identity}@example.test",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=f"Contract consumer {identity}",
            description="",
            functional_owner_id=actor.id,
        )
        other_domain = Domain(
            name=f"Cross-domain contract {identity}",
            description="",
            functional_owner_id=actor.id,
        )
        db.add_all([domain, other_domain])
        db.flush()
        product = DataProduct(
            name=f"Contract coverage {identity}",
            definition="A published Product for contractual consumer measurement",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=actor.id,
            domain_id=domain.id,
            certification_status=False,
            status="build",
        )
        db.add(product)
        db.flush()
        publish_fixture(db, product, actor=actor)
        effective_date = datetime.now(UTC).date()
        consumer_ids: list[int] = []

        # The same Use Case may hold multiple contracts, including rejected requests.
        for position, contracts in enumerate(contract_groups):
            consumer = UseCase(
                name=f"Contract consumer {position} {identity}",
                description="",
                business_objective="",
                type="offensive",
                use_case_owner_id=actor.id,
                domain_id=other_domain.id if position == 1 else domain.id,
                status="active",
            )
            db.add(consumer)
            db.flush()
            consumer_ids.append(consumer.id)
            for qualifies in contracts:
                contract = DataUseContract(
                    use_case_activity=UseCaseActivity(
                        use_case=consumer,
                        name=f"Contract scope {uuid4().hex}",
                        description="Use data in this scenario",
                    ),
                    purpose="Contractual consumer coverage",
                    justification="A scoped maturity regression fixture",
                    start_date=effective_date,
                    status="approved" if qualifies else "rejected",
                    requested_by_user_id=actor.id,
                )
                db.add(contract)
                db.flush()
                db.add(
                    DataUseContractDataProduct(
                        data_use_contract_id=contract.id,
                        data_product_id=product.id,
                        data_product_owner_id=actor.id,
                        approval_status="approved",
                    )
                )

        # A discovery association without a contract must never become a consumer.
        discovery_only = UseCase(
            name=f"Discovery only {identity}",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=actor.id,
            domain_id=domain.id,
            status="active",
        )
        db.add(discovery_only)
        db.flush()
        db.add(
            DataProductUseCase(
                data_product_id=product.id, use_case_id=discovery_only.id
            )
        )
        db.flush()

        # Exercise the real PostgreSQL aggregate through the public governance projection.
        context = get_governance_context(
            db, actor, "data_product", product.id, sections=("consuming_use_cases",)
        )
        section = context.sections[0]
        expected = dict(zip(consumer_ids, expected_qualifications, strict=True))
        assert section.pagination.total == len(expected)
        assert len(section.items) == len(expected)
        assert {item.evidence_id: item.qualifies for item in section.items} == expected
        for item in section.items:
            assert item.evidence_id is not None
            assert item.reason_code == (
                "current_contractual_consumer"
                if expected[item.evidence_id]
                else "contract_does_not_qualify"
            )
            assert item.details["cross_domain"] is (item.evidence_id == consumer_ids[1])

        # The KPI explanation must agree with distinct consumers, not the contract count.
        explanation = explain_record(
            db, actor, "data_products_without_consuming_use_cases", product.id
        )
        assert explanation.eligible
        assert explanation.matches_numerator is (expected_count == 0)
        assert (
            f"Distinct qualifying contracted Use Case count: {expected_count}."
            in explanation.caveats
        )
        db.rollback()
