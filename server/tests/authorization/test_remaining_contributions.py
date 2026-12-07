"""Real PostgreSQL write boundaries for the remaining contribution groups."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, cast

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.assets import service as assets
from app.assets.model import Asset, AssetType
from app.assets.schemas import AssetBusinessMetadataUpdate, AssetCreate
from app.business_rules import service as rules
from app.business_rules.schemas import BusinessRuleCreate, BusinessRuleVersionCreate
from app.business_terms import service as terms
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.critical_data_elements import service as cdes
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.schemas import CDECreate, CDEPatch
from app.data_issues import service as issues
from app.data_issues.model import DataIssue
from app.data_issues.schemas import IssueCreate, IssuePatch
from app.data_quality import service as quality
from app.data_quality.model import DataQualityExecution, DataQualityResult
from app.data_quality.schemas import (
    DataQualityCheckCreate,
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.domains.feature_scope import DomainFeatureScope, FeatureScopeValues
from app.glossaries import service as glossaries
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite
from app.source_systems.model import SourceSystem
from app.use_cases import service as cases
from app.use_cases.model import UseCaseActivity
from app.use_cases.schemas import UseCasePatch, UseCaseWrite
from tests.authorization.test_contributions import catalogue as catalogue


def refused(db, operation: Callable[[], object], group: str) -> None:
    # Check denial before ending the failed transaction, then verify no staged changes survive rollback.
    with pytest.raises(HTTPException) as caught:
        operation()
    assert caught.value.status_code == 403
    detail = cast(object, caught.value.detail)
    assert isinstance(detail, dict)
    assert detail["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    assert detail["group"] == group
    db.rollback()


def glossary_write(actor, domain, *, collection=False):
    # The shared container table still has distinct Glossary and Collection contribution groups.
    return GlossaryWrite(
        name="Context",
        description="",
        domain_id=domain.id,
        glossary_owner_id=actor.id,
        status="public",
        is_collection=collection,
    )


@pytest.mark.parametrize(
    "collection,group",
    [(False, "glossary_business_terms"), (True, "business_logical_modelling")],
)
def test_container_creation_and_moves_check_both_scopes(catalogue, collection, group):
    db, actor, restricted, enabled, _ = catalogue
    refused(
        db,
        lambda: glossaries.create_glossary(
            glossary_write(actor, restricted, collection=collection), db, actor
        ),
        group,
    )
    row = glossaries.create_glossary(
        glossary_write(actor, enabled, collection=collection), db, actor
    )
    refused(
        db,
        lambda: glossaries.update_glossary(
            row.id, glossary_write(actor, restricted, collection=collection), db, actor
        ),
        group,
    )
    assert db.get(Glossary, row.id).domain_id == enabled.id
    db.add(
        DomainFeatureScope(
            domain_id=enabled.id,
            **dict.fromkeys(FeatureScopeValues.model_fields, False),
        )
    )
    db.commit()
    refused(db, lambda: glossaries.delete_glossary(row.id, db, actor), group)
    assert glossaries.read_glossary(row.id, db, actor).name == "Context"


@pytest.mark.parametrize(
    "kind,group",
    [
        ("business_term", "glossary_business_terms"),
        ("business_object", "business_logical_modelling"),
        ("business_attribute", "business_logical_modelling"),
    ],
)
def test_term_writes_and_kind_changes_are_restricted(catalogue, kind, group):
    db, actor, _, domain, _ = catalogue
    glossary = glossaries.create_glossary(glossary_write(actor, domain), db, actor)
    parent = (
        terms.create_term(
            db,
            BusinessTermCreate(
                name="Object",
                definition="Meaning",
                kind="business_object",
                glossary_id=glossary.id,
                business_term_owner_id=actor.id,
            ),
            actor,
        )
        if kind == "business_attribute"
        else None
    )
    data = BusinessTermCreate(
        name="Subject",
        definition="Meaning",
        kind=kind,
        parent_id=parent.id if parent else None,
        glossary_id=glossary.id,
        business_term_owner_id=actor.id,
    )
    term = terms.create_term(db, data, actor)
    db.add(DomainFeatureScope(domain_id=domain.id, **{group + "_enabled": False}))
    db.commit()
    revision = term.working_revision_id
    assert revision is not None
    before = db.scalar(select(func.count()).select_from(BusinessTerm))
    refused(
        db,
        lambda: terms.create_term(
            db, data.model_copy(update={"name": "Blocked"}), actor
        ),
        group,
    )
    refused(
        db,
        lambda: terms.save_working_revision(
            db,
            term.id,
            WorkingRevisionWrite(name="Edited", definition="Changed", properties=[]),
            actor,
            term.row_version,
        ),
        group,
    )
    refused(
        db,
        lambda: terms.publish_working_revision(
            db, term.id, revision, actor, term.row_version
        ),
        group,
    )
    refused(
        db,
        lambda: terms.set_archived(db, term.id, True, actor, term.row_version),
        group,
    )
    assert db.scalar(select(func.count()).select_from(BusinessTerm)) == before
    assert db.get(BusinessTerm, term.id).name == "Subject"


def case_write(actor, domain):
    # Use Cases retain their exact functional ownership and default contribution behavior.
    return UseCaseWrite(
        name="Consumer",
        description="Purpose",
        business_objective="Outcome",
        type="defensive",
        use_case_owner_id=actor.id,
        domain_id=domain.id,
    )


def test_use_case_create_and_destination_recheck(catalogue):
    db, actor, restricted, enabled, _ = catalogue
    refused(
        db,
        lambda: cases.create_use_case(case_write(actor, restricted), db, actor),
        "delivery_consumption",
    )
    case = cases.create_use_case(case_write(actor, enabled), db, actor)
    refused(
        db,
        lambda: cases.update_use_case(
            case.id, UseCasePatch(domain_id=restricted.id), db, actor
        ),
        "delivery_consumption",
    )
    assert cases.read_use_case(case.id, db, actor).domain_id == enabled.id


def test_rule_and_cde_writes_keep_history_unchanged(catalogue):
    db, actor, restricted, enabled, _ = catalogue
    data = BusinessRuleCreate(
        rule_key="TEST",
        name="Requirement",
        code="REQ",
        rule_type="VALIDATION",
        data_domain_id=enabled.id,
    )
    rule = rules.create(db, actor, data)
    glossary = glossaries.create_glossary(glossary_write(actor, enabled), db, actor)
    term = terms.create_term(
        db,
        BusinessTermCreate(
            name="Meaning",
            definition="Meaning",
            glossary_id=glossary.id,
            business_term_owner_id=actor.id,
        ),
        actor,
    )
    designation = cdes.create(
        db,
        actor,
        CDECreate(
            business_term_id=term.id,
            data_domain_id=enabled.id,
            criticality=Criticality.HIGH,
            justification="Reason",
        ),
    )
    db.add(
        DomainFeatureScope(
            domain_id=enabled.id,
            quality_remediation_enabled=False,
            business_logical_modelling_enabled=False,
        )
    )
    db.commit()
    refused(
        db,
        lambda: rules.create(db, actor, data.model_copy(update={"rule_key": "NEW"})),
        "quality_remediation",
    )
    refused(
        db,
        lambda: rules.create_version(
            db,
            actor,
            rule.id,
            BusinessRuleVersionCreate(name="Changed", data_domain_id=restricted.id),
        ),
        "quality_remediation",
    )
    refused(db, lambda: rules.delete_rule(db, actor, rule.id), "quality_remediation")
    refused(
        db,
        lambda: cdes.update(
            db,
            actor,
            designation.id,
            CDEPatch(justification="Changed"),
            designation.row_version,
        ),
        "business_logical_modelling",
    )
    actions: tuple[Literal["approve", "retire"], ...] = ("approve", "retire")
    for action in actions:
        refused(
            db,
            lambda action=action: cdes.transition(
                db, actor, designation.id, action, designation.row_version
            ),
            "business_logical_modelling",
        )
    assert rules.read(db, actor, rule.id).name == "Requirement"
    assert cdes.read(db, actor, designation.id).justification == "Reason"


def asset_fixture(db, actor, domain):
    # Asset governance follows the resolved source domain while its quality group remains independent.
    kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert kind is not None
    source = SourceSystem(
        code="quality",
        name="Quality",
        source_type="test",
        data_domain_id=domain.id,
        is_active=True,
    )
    db.add(source)
    db.commit()
    return assets.create_asset(
        AssetCreate(name="Records", asset_type_id=kind.id, source_system_id=source.id),
        db,
        actor,
    )


def test_measurements_are_not_an_operational_bypass(catalogue):
    db, actor, _, domain, _ = catalogue
    asset = asset_fixture(db, actor, domain)
    check = quality.create_check(
        db, actor, DataQualityCheckCreate(name="Validity", asset_id=asset.id)
    )
    db.add(DomainFeatureScope(domain_id=domain.id, quality_remediation_enabled=False))
    db.commit()
    refused(
        db,
        lambda: quality.create_execution(
            db,
            actor,
            DataQualityExecutionCreate(
                started_at=datetime.now(UTC),
                results=[DataQualityResultInput(check_id=check.id, outcome="pass")],
            ),
        ),
        "quality_remediation",
    )
    assert db.scalar(select(func.count()).select_from(DataQualityExecution)) == 0
    assert db.scalar(select(func.count()).select_from(DataQualityResult)) == 0
    # Restricting measurements must not prevent otherwise permitted Asset metadata editing.
    assets.update_asset_business_metadata(
        asset.id, AssetBusinessMetadataUpdate(description="Allowed metadata"), db, actor
    )
    assert db.get(Asset, asset.id).description == "Allowed metadata"


def test_issue_creation_and_progression_recheck(catalogue):
    db, actor, restricted, domain, _ = catalogue
    payload = IssueCreate(
        title="Concern", description="Investigate", data_domain_id=domain.id
    )
    issue = issues.report_issue(db, actor, payload)
    db.add(DomainFeatureScope(domain_id=domain.id, quality_remediation_enabled=False))
    db.commit()
    refused(db, lambda: issues.report_issue(db, actor, payload), "quality_remediation")
    refused(
        db,
        lambda: issues.edit_issue(
            db,
            actor,
            issue.id,
            issue.version,
            IssuePatch(title="Changed", expected_version=issue.version),
        ),
        "quality_remediation",
    )
    assert db.get(DataIssue, issue.id).title == "Concern"


def test_kind_change_cannot_escape_a_restricted_group(catalogue):
    # A general Term cannot become an Object to escape its existing group, or enter a disabled destination group.
    db, actor, _, domain, _ = catalogue
    glossary = glossaries.create_glossary(glossary_write(actor, domain), db, actor)
    term = terms.create_term(
        db,
        BusinessTermCreate(
            name="Meaning",
            definition="Meaning",
            glossary_id=glossary.id,
            business_term_owner_id=actor.id,
        ),
        actor,
    )
    setting = DomainFeatureScope(
        domain_id=domain.id, business_logical_modelling_enabled=False
    )
    db.add(setting)
    db.commit()
    proposed = WorkingRevisionWrite(
        name="Meaning", definition="Meaning", kind="business_object", properties=[]
    )
    refused(
        db,
        lambda: terms.save_working_revision(
            db, term.id, proposed, actor, term.row_version
        ),
        "business_logical_modelling",
    )
    setting.business_logical_modelling_enabled = True
    setting.glossary_business_terms_enabled = False
    db.commit()
    refused(
        db,
        lambda: terms.save_working_revision(
            db, term.id, proposed, actor, term.row_version
        ),
        "glossary_business_terms",
    )
    assert not db.get(Glossary, glossary.id).is_collection
    assert db.get(BusinessTerm, term.id).kind == "business_term"


def test_consumer_contract_and_benefits_follow_use_case_while_rejection_stays_available(
    catalogue,
):
    # Consumer authoring follows the Use Case; each supplier decision independently follows its Product.
    from datetime import date

    from app.business_values import service as values
    from app.business_values.enums import (
        BusinessValueSource,
        Category,
        Frequency,
        Impact,
        ValueType,
    )
    from app.business_values.schemas import BusinessValueCreate, BusinessValuePatch
    from app.data_products.model import DataProduct
    from app.data_use_contracts import service as contracts
    from app.data_use_contracts.models import (
        DataUseContract,
        DataUseContractDataProduct,
    )
    from app.data_use_contracts.schemas import (
        DataUseContractCreate,
        DataUseContractUpdate,
    )

    db, actor, _, domain, _ = catalogue
    case = cases.create_use_case(case_write(actor, domain), db, actor)
    benefit = values.create_value(
        case.id,
        BusinessValueCreate(
            name="Benefit",
            value_type=ValueType.QUALITATIVE,
            category=Category.QUALITY,
            frequency=Frequency.ONE_OFF,
            impact=Impact.MEDIUM,
            source=BusinessValueSource.MANUAL,
        ),
        db,
        actor,
    )
    product = DataProduct(
        name="Supplier",
        definition="Supplier content",
        type="subject-oriented",
        status="build",
        update_frequency="daily",
        domain_id=domain.id,
        data_product_owner_id=actor.id,
        certification_status=False,
    )
    db.add(product)
    db.flush()
    contract = DataUseContract(
        use_case_activity=UseCaseActivity(
            use_case=case, name="Test activity", description="Use data in this scenario"
        ),
        purpose="Purpose",
        justification="Reason",
        start_date=date.today(),
        status="proposed",
        requested_by_user_id=actor.id,
    )
    db.add(contract)
    db.flush()
    approval = DataUseContractDataProduct(
        data_use_contract_id=contract.id,
        data_product_id=product.id,
        data_product_owner_id=actor.id,
        approval_status="pending",
    )
    db.add(approval)
    db.commit()
    db.add(DomainFeatureScope(domain_id=domain.id, delivery_consumption_enabled=False))
    db.commit()
    refused(
        db,
        lambda: values.update_value(
            benefit.id,
            BusinessValuePatch(name="Changed"),
            benefit.row_version,
            db,
            actor,
        ),
        "delivery_consumption",
    )
    refused(
        db,
        lambda: values.delete_value(benefit.id, benefit.row_version, db, actor),
        "delivery_consumption",
    )
    refused(
        db,
        lambda: contracts.add_data_use_contract(
            DataUseContractCreate(
                use_case_activity_id=contract.use_case_activity_id,
                data_product_ids=[product.id],
                purpose="Another request",
                justification="Reason",
                start_date=date.today(),
            ),
            db,
            actor,
        ),
        "delivery_consumption",
    )
    refused(
        db,
        lambda: contracts.update_data_use_contract(
            contract.id,
            DataUseContractUpdate(
                purpose="Changed", justification="Reason", start_date=date.today()
            ),
            db,
            actor,
        ),
        "delivery_consumption",
    )
    refused(
        db,
        lambda: contracts.approve_data_product(contract.id, product.id, db, actor),
        "delivery_consumption",
    )
    assert db.get(DataUseContractDataProduct, approval.id).approval_status == "pending"
    rejected = contracts.reject_data_product(
        contract.id, product.id, db, actor, "Do not proceed"
    )
    assert rejected.approval_status == "rejected"


def test_shared_working_kind_is_rechecked_for_edits_publication_and_discard(catalogue):
    # Served Term meaning and proposed Object meaning have different groups until publication.
    from app.authorization.capabilities import effective_capabilities

    db, actor, _, domain, _ = catalogue
    glossary = glossaries.create_glossary(glossary_write(actor, domain), db, actor)
    term = terms.create_term(
        db,
        BusinessTermCreate(
            name="Meaning",
            definition="Meaning",
            status="published",
            glossary_id=glossary.id,
            business_term_owner_id=actor.id,
        ),
        actor,
    )
    terms.save_working_revision(
        db,
        term.id,
        WorkingRevisionWrite(
            name="Proposed object",
            definition="Meaning",
            kind="business_object",
            properties=[],
        ),
        actor,
        term.row_version,
    )
    assert term.kind == "business_term"
    revision = term.working_revision_id
    assert revision is not None
    db.add(
        DomainFeatureScope(
            domain_id=domain.id, business_logical_modelling_enabled=False
        )
    )
    db.commit()
    refused(
        db,
        lambda: terms.publish_working_revision(
            db, term.id, revision, actor, term.row_version
        ),
        "business_logical_modelling",
    )
    refused(
        db,
        lambda: terms.save_working_revision(
            db,
            term.id,
            WorkingRevisionWrite(
                name="Edited proposal", definition="Meaning", properties=[]
            ),
            actor,
            term.row_version,
        ),
        "business_logical_modelling",
    )
    refused(
        db,
        lambda: terms.discard_working_revision(db, term.id, actor, term.row_version),
        "business_logical_modelling",
    )
    capabilities = effective_capabilities(
        db, actor, "business_term", resource_id=term.id
    )
    assert not capabilities.publish
    assert capabilities.contribution_restriction is not None
    assert capabilities.contribution_restriction.group == "business_logical_modelling"
    assert db.get(BusinessTerm, term.id).working_revision_id == revision


def test_collection_move_checks_general_terms_without_coupling_their_creation(
    catalogue,
):
    # A Collection can contain ordinary Terms; moving it must preserve those Terms' own accountable group.
    from app.domains.model import Domain

    db, actor, _, source, _ = catalogue
    destination = Domain(
        name="Other domain", description="", functional_owner_id=actor.id
    )
    db.add(destination)
    db.flush()
    db.add(
        DomainFeatureScope(
            domain_id=destination.id, glossary_business_terms_enabled=False
        )
    )
    db.commit()
    collection = glossaries.create_glossary(
        glossary_write(actor, source, collection=True), db, actor
    )
    data = BusinessTermCreate(
        name="Meaning",
        definition="Meaning",
        glossary_id=collection.id,
        business_term_owner_id=actor.id,
    )
    terms.create_term(db, data, actor)
    refused(
        db,
        lambda: glossaries.update_glossary(
            collection.id,
            glossary_write(actor, destination, collection=True),
            db,
            actor,
        ),
        "glossary_business_terms",
    )
    assert db.get(Glossary, collection.id).domain_id == source.id
    from app.authorization.capabilities import effective_capabilities

    permissions = effective_capabilities(
        db, actor, "collection", resource_id=collection.id, domain_id=destination.id
    )
    assert not permissions.edit
    assert permissions.contribution_restriction is not None
    assert permissions.contribution_restriction.group == "glossary_business_terms"
    # Creating a general Term does not edit the existing Collection's kind or its modelling content.
    db.add(
        DomainFeatureScope(
            domain_id=source.id, business_logical_modelling_enabled=False
        )
    )
    db.commit()
    created = terms.create_term(
        db, data.model_copy(update={"name": "Independent meaning"}), actor
    )
    assert created.kind == "business_term"


def test_import_confirmation_rechecks_after_preview_and_reports_restricted_readiness(
    catalogue,
):
    # A valid reviewed DBML document cannot authorize a later import after its destination is paused.
    from app.logical_data_models import import_service
    from app.logical_data_models.import_schemas import LogicalImportRequest
    from app.logical_data_models.model import LogicalDataModel

    db, actor, _, domain, _ = catalogue
    request = LogicalImportRequest(
        name="Model",
        filename="model.dbml",
        content="Table records {\n id integer [pk]\n}",
        data_domain_id=domain.id,
    )
    preview = import_service.preview_import(db, actor, request)
    assert not preview.errors and preview.preview_token
    request = request.model_copy(update={"preview_token": preview.preview_token})
    setting = DomainFeatureScope(
        domain_id=domain.id, business_logical_modelling_enabled=False
    )
    db.add(setting)
    db.commit()
    refused(
        db,
        lambda: import_service.commit_import(db, actor, request),
        "business_logical_modelling",
    )
    assert db.scalar(select(func.count()).select_from(LogicalDataModel)) == 0
    restricted = import_service.preview_import(db, actor, request)
    assert restricted.errors and restricted.preview_token is None
    db.delete(setting)
    db.commit()
    assert not import_service.preview_import(db, actor, request).errors


def test_asset_creation_capability_follows_selected_source_and_unassigned_exception(
    catalogue,
):
    # An eligible unrelated Domain cannot authorize creating Assets under a restricted Source's default scope.
    from app.authorization.capabilities import effective_capabilities

    db, actor, restricted, enabled, _ = catalogue
    source = SourceSystem(
        code="restricted",
        name="Restricted source",
        source_type="test",
        data_domain_id=restricted.id,
        is_active=True,
    )
    db.add(source)
    db.commit()
    assert not effective_capabilities(
        db, actor, "data_asset", source_system_id=source.id
    ).create
    source.data_domain_id = enabled.id
    db.commit()
    assert effective_capabilities(
        db, actor, "data_asset", source_system_id=source.id
    ).create
    db.add(DomainFeatureScope(domain_id=enabled.id, catalogue_foundation_enabled=False))
    db.commit()
    # This keeps the reviewed shared/unassigned Asset exception, rather than adding an administrator bypass within a domain.
    assert effective_capabilities(db, actor, "data_asset").create
    assert not effective_capabilities(
        db, actor, "data_asset", source_system_id=source.id
    ).create


def test_stale_asset_and_source_snapshots_cannot_authorize_a_write(catalogue):
    # A long-lived engineering session must use the accountable domain stored now, rather than its earlier ORM snapshot.
    from sqlalchemy import update
    from sqlalchemy.orm import Session

    db, actor, restricted, domain, engine = catalogue
    asset = asset_fixture(db, actor, domain)
    source = db.get(SourceSystem, asset.source_system_id)
    assert source is not None and source.data_domain_id == domain.id
    with Session(engine) as concurrent:
        concurrent.execute(
            update(SourceSystem)
            .where(SourceSystem.id == source.id)
            .values(data_domain_id=restricted.id)
        )
        # Legacy unresolved Assets follow the Source default; stored resolved assignments would intentionally retain their own scope.
        concurrent.execute(
            update(Asset)
            .where(Asset.id == asset.id)
            .values(assignment_resolved_at=None, effective_data_domain_id=None)
        )
        concurrent.commit()
        assert (
            concurrent.scalar(
                select(Asset.effective_domain_id).where(Asset.id == asset.id)
            )
            == restricted.id
        )
    assert source.data_domain_id == domain.id
    refused(
        db,
        lambda: assets.update_asset_business_metadata(
            asset.id,
            AssetBusinessMetadataUpdate(description="Must not persist"),
            db,
            actor,
        ),
        "catalogue_foundation",
    )
    assert db.get(Asset, asset.id).description is None


def test_publication_references_do_not_edit_unchanged_asset_descriptions(catalogue):
    # Reusing existing metadata is a reference; replacing that metadata is a separate Foundation contribution.
    db, actor, _, domain, _ = catalogue
    asset = asset_fixture(db, actor, domain)
    db.add(DomainFeatureScope(domain_id=domain.id, catalogue_foundation_enabled=False))
    db.commit()
    assert not assets.stage_asset_description(asset, None, db, actor)
    refused(
        db,
        lambda: assets.stage_asset_description(asset, "New definition", db, actor),
        "catalogue_foundation",
    )
    assert db.get(Asset, asset.id).description is None


def test_measurement_and_routed_issue_updates_are_atomic(catalogue):
    # A permitted Asset measurement cannot silently edit an existing Issue owned by a restricted Domain.
    db, actor, restricted, domain, _ = catalogue
    asset = asset_fixture(db, actor, domain)
    check = quality.create_check(
        db, actor, DataQualityCheckCreate(name="Validity", asset_id=asset.id)
    )
    first = quality.create_execution(
        db,
        actor,
        DataQualityExecutionCreate(
            started_at=datetime.now(UTC),
            results=[DataQualityResultInput(check_id=check.id, outcome="fail")],
        ),
    )
    issue = db.scalar(select(DataIssue))
    assert issue is not None
    issue.data_domain_id = restricted.id
    db.commit()
    executions = db.scalar(select(func.count()).select_from(DataQualityExecution))
    results = db.scalar(select(func.count()).select_from(DataQualityResult))
    refused(
        db,
        lambda: quality.create_execution(
            db,
            actor,
            DataQualityExecutionCreate(
                started_at=datetime.now(UTC),
                results=[DataQualityResultInput(check_id=check.id, outcome="pass")],
            ),
        ),
        "quality_remediation",
    )
    assert (
        db.scalar(select(func.count()).select_from(DataQualityExecution)) == executions
    )
    assert db.scalar(select(func.count()).select_from(DataQualityResult)) == results
    assert quality.read_execution(db, first.id).id == first.id
