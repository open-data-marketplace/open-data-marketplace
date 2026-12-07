"""Real PostgreSQL capability projections restrict actions while preserving catalogue visibility."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.authorization.capabilities import (
    effective_capabilities,
    effective_capabilities_for_domains,
)
from app.business_rules.service import management_domains
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.critical_data_elements.service import options as cde_options
from app.data_issues.authorization import DataIssuePermission
from app.data_issues.model import DataIssue
from app.data_issues.service import permissions as issue_permissions
from app.data_products.detail_service import publication_detail
from app.data_products.schemas import DataProductCreate
from app.data_products.service import create_data_product
from app.domains.feature_scope import DomainFeatureScope, FeatureScopeValues
from app.glossaries.model import Glossary
from app.logical_data_models.import_service import options as import_options
from app.logical_data_models.model import (
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.tags.authorization import assignment_permissions
from app.tags.entity_types import TagEntityType
from tests.authorization.test_contributions import catalogue as catalogue


@pytest.mark.parametrize(
    "resource",
    [
        "data_product",
        "use_case",
        "glossary",
        "collection",
        "business_rule",
        "logical_data_model",
        "data_issue",
        "critical_data_element",
    ],
)
def test_global_creation_uses_any_eligible_domain_and_exact_destination(
    catalogue, resource
):
    # A restricted parent never hides global Create when its child independently permits contributions.
    db, actor, parent, child, _engine = catalogue
    assert effective_capabilities(db, actor, resource).create
    assert not effective_capabilities(db, actor, resource, domain_id=parent.id).create
    assert effective_capabilities(db, actor, resource, domain_id=child.id).create
    page = effective_capabilities_for_domains(
        db, actor, resource, [parent.id, child.id]
    )
    assert [item.capabilities.create for item in page.items] == [False, True]
    assert page.items[0].capabilities.contribution_restriction is not None
    assert page.items[0].capabilities.contribution_restriction.group is not None
    # No configuration row is an enabled destination, independently of its parent's row.
    assert db.get(DomainFeatureScope, child.id) is None


def test_global_creation_disappears_without_destinations_and_reset_restores_it(
    catalogue,
):
    # Administrators explicitly enable contributions; they have no silent bypass for domain content.
    db, actor, _parent, child, _engine = catalogue
    settings = DomainFeatureScope(
        domain_id=child.id, **dict.fromkeys(FeatureScopeValues.model_fields, False)
    )
    db.add(settings)
    db.commit()
    assert not effective_capabilities(db, actor, "data_product").create
    assert not effective_capabilities(db, actor, "data_issue").create
    # Enterprise CDEs retain their documented unassigned-domain authority.
    assert cde_options(db, actor).enterprise
    assert not cde_options(db, actor).domains
    db.delete(settings)
    db.commit()
    assert effective_capabilities(db, actor, "data_product").create


def test_custom_destination_options_filter_contributions_only(catalogue):
    # Rule, CDE and import pickers filter accountable destinations, not overview inventories.
    db, actor, parent, child, _engine = catalogue
    assert [row.id for row in management_domains(db, actor)] == [child.id]
    assert [row.id for row in cde_options(db, actor).domains] == [child.id]
    assert [row.id for row in import_options(db, actor).domains] == [child.id]
    assert (
        db.scalar(select(type(parent).id).where(type(parent).id == parent.id))
        == parent.id
    )
    issue = DataIssue(data_domain_id=parent.id, reporter_id=actor.id, status="NEW")
    assert not any(issue_permissions(db, actor, issue).values())
    issue.data_domain_id = child.id
    assert issue_permissions(db, actor, issue)[DataIssuePermission.EDIT]


def test_product_permissions_and_proposed_domain_follow_current_policy(catalogue):
    # Custom publication controls and ordinary editor capabilities agree without withholding Product details.
    db, actor, parent, child, _engine = catalogue
    product = create_data_product(
        DataProductCreate(
            name="Scoped Product",
            definition="Fixture",
            type="subject-oriented",
            status="build",
            update_frequency="daily",
            domain_id=child.id,
            data_product_owner_id=actor.id,
            certification_status=False,
        ),
        db,
        actor,
    )
    assert publication_detail(product.id, db, actor).permissions.can_manage
    assert effective_capabilities(
        db, actor, "data_product", resource_id=product.id
    ).manage_classification
    proposed = effective_capabilities(
        db, actor, "data_product", resource_id=product.id, domain_id=parent.id
    )
    assert not proposed.edit and proposed.contribution_restriction is not None
    db.add(DomainFeatureScope(domain_id=child.id, delivery_consumption_enabled=False))
    db.commit()
    controls = publication_detail(product.id, db, actor)
    assert controls.data_product_id == product.id
    assert not controls.permissions.can_manage
    assert not controls.permissions.can_publish
    assert not controls.permissions.can_create_major
    assert controls.next_major.reason is not None
    assert "disabled" in controls.next_major.reason.lower()
    capabilities = effective_capabilities(
        db, actor, "data_product", resource_id=product.id
    )
    assert (
        not capabilities.edit
        and not capabilities.delete
        and not capabilities.manage_assets
    )
    assert capabilities.manage_classification
    settings = db.get(DomainFeatureScope, child.id)
    assert settings is not None
    settings.catalogue_foundation_enabled = False
    db.commit()
    assert not effective_capabilities(
        db, actor, "data_product", resource_id=product.id
    ).manage_classification


def test_embedded_tag_actions_follow_catalog_foundation_for_all_business_kinds(
    catalogue,
):
    # Both kinds use Catalog foundation for Tag assignment and keep their own authoring groups.
    db, actor, _parent, child, _engine = catalogue
    db.add(DomainFeatureScope(domain_id=child.id, catalogue_foundation_enabled=False))
    glossary = Glossary(
        name="Readable context",
        description="",
        domain_id=child.id,
        glossary_owner_id=actor.id,
        status="public",
    )
    db.add(glossary)
    db.flush()
    term = BusinessTerm(
        name="Term",
        definition="Meaning",
        glossary_id=glossary.id,
        business_term_owner_id=actor.id,
        kind="business_term",
    )
    object_ = BusinessTerm(
        name="Object",
        definition="Structure",
        glossary_id=glossary.id,
        business_term_owner_id=actor.id,
        kind="business_object",
    )
    db.add_all([term, object_])
    db.commit()
    controls = effective_capabilities(db, actor, "glossary", resource_id=glossary.id)
    assert controls.edit and controls.read_contribution_history
    assert not assignment_permissions(
        db, actor, TagEntityType.BUSINESS_TERM, term.id
    ).can_assign
    assert not assignment_permissions(
        db, actor, TagEntityType.BUSINESS_TERM, object_.id
    ).can_assign


def test_http_permissions_keep_mapping_history_readable_while_creation_is_restricted(
    catalogue,
):
    # HTTP projections separate earlier proposal reads from new contributions without granting new authority.
    db, actor, _parent, child, _engine = catalogue
    model = LogicalDataModel(
        name="Scoped model", code="SCOPE", data_domain_id=child.id, status="published"
    )
    db.add(model)
    db.add(
        DomainFeatureScope(domain_id=child.id, business_logical_modelling_enabled=False)
    )
    db.commit()
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app)
        access = client.get(
            f"/logical-data-models/{model.id}/ai-mapping-analyses/access"
        )
        assert access.status_code == 200
        assert access.json() == {"can_read": True, "can_manage": False}
        controls = client.get(
            "/authorization/capabilities",
            params={"resource_type": "logical_data_model", "resource_id": model.id},
        )
        assert controls.status_code == 200
        assert controls.json()["read_contribution_history"]
        assert not controls.json()["edit"]
        assert (
            controls.json()["contribution_restriction"]["code"]
            == "DOMAIN_CONTRIBUTION_DISABLED"
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_asset_metadata_and_mapping_sections_include_existing_model_scopes(catalogue):
    # Pausing catalogue metadata leaves logical work independent, but an existing restricted Model cannot be escaped by relinking.
    db, actor, parent, child, _engine = catalogue
    kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
    if kind is None:
        kind = AssetType(code="table", name="Table")
        db.add(kind)
        db.flush()
    asset = Asset(name="Scope table", asset_type_id=kind.id, data_domain_id=child.id)
    settings = DomainFeatureScope(
        domain_id=child.id, catalogue_foundation_enabled=False
    )
    db.add_all([asset, settings])
    db.commit()
    controls = effective_capabilities(db, actor, "data_asset", resource_id=asset.id)
    assert not controls.edit and controls.manage_logical_mappings
    settings.catalogue_foundation_enabled = True
    settings.business_logical_modelling_enabled = False
    db.commit()
    controls = effective_capabilities(db, actor, "data_asset", resource_id=asset.id)
    assert controls.edit and not controls.manage_logical_mappings
    settings.business_logical_modelling_enabled = True
    model = LogicalDataModel(
        name="Other accountable Model",
        code="OTHER",
        data_domain_id=parent.id,
        status="published",
    )
    db.add(model)
    db.flush()
    entity = LogicalEntity(
        logical_data_model_id=model.id, name="Entity", code="ENTITY", status="published"
    )
    db.add(entity)
    db.flush()
    db.add(LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=asset.id))
    db.commit()
    controls = effective_capabilities(db, actor, "data_asset", resource_id=asset.id)
    assert controls.edit and not controls.manage_logical_mappings
