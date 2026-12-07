"""Delivery restrictions protect every Product authoring channel while preserving read evidence."""

from copy import deepcopy
from typing import cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.audit.model import AuditRecord
from app.authorization.principal import AgentPrincipal
from app.business_terms import service as terms
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate
from app.classifications.definitions import ClassificationTargetType
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import (
    AssignmentCreate,
    AssignmentPatch,
    TargetReference,
)
from app.classifications.service import ClassificationService
from app.data_products import publication_service as publishing
from app.data_products import service
from app.data_products.model import (
    ApplicationProductCreation,
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductFamily,
    DataProductOwnershipTask,
    DataProductRelease,
    DataProductUseCase,
)
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublishRequest,
    UiPublicationRequest,
)
from app.data_products.schemas import (
    DataProductCreate,
    DataProductUpdate,
)
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.tags import assignment_service as tag_assignments
from app.tags import service as tag_definitions
from app.tags.entity_types import TagEntityType
from app.tags.models import TagAssignment
from app.tags.schemas import TagCreate
from tests.data_products.test_application_data_products_mysql import (
    independent_declaration as independent_declaration,
)
from tests.data_products.test_product_publications_mysql import (
    catalog,
    programmatic_catalog,
    publish,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.data_products.test_programmatic_publication_rules_mysql import (
    application_table as application_table,
)
from tests.external_applications.test_external_applications_mysql import login
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)


def restrict(world, domain_id, *, catalogue_foundation=False):
    # Pause the tested contribution group while keeping existing read grants.
    row = world.db.get(DomainFeatureScope, domain_id)
    if row is None:
        row = DomainFeatureScope(domain_id=domain_id)
        world.db.add(row)
    if catalogue_foundation:
        row.catalogue_foundation_enabled = False
    else:
        row.delivery_consumption_enabled = False
    world.db.commit()


def counts(world):
    # Denials must not create or remove content, ownership work, receipts, evidence or success audit events.
    return {
        model.__tablename__: world.db.scalar(
            select(func.count())
            .select_from(model)
            .where(AuditRecord.outcome == "success")
        )
        if model is AuditRecord
        else world.db.scalar(select(func.count()).select_from(model))
        for model in [
            DataProduct,
            DataProductFamily,
            DataProductAsset,
            DataProductUseCase,
            DataProductBusinessTerm,
            DataProductOwnershipTask,
            DataProductRelease,
            ApplicationProductCreation,
            BusinessTermRevision,
            AuditRecord,
            TagAssignment,
            ClassificationAssignment,
        ]
    }


def denied(world, operation, *, group="delivery_consumption"):
    # Check the stable policy explanation and committed database effects together.
    before = counts(world)
    with pytest.raises(HTTPException) as error:
        operation()
    assert error.value.status_code == 403
    detail = cast(object, error.value.detail)
    assert isinstance(detail, dict)
    assert detail["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    assert detail["group"] == group
    assert counts(world) == before


def test_human_creation_editing_membership_and_context_are_restricted(world):
    # Administrative authority remains necessary but cannot bypass a disabled contribution group.
    product, table, column, _ = catalog(world, expose_columns=False)
    service.link_use_case(product.id, world.case.id, world.db, world.requester)
    restrict(world, product.domain_id)
    denied(
        world,
        lambda: service.create_data_product(
            DataProductCreate(
                name="Paused creation",
                certification_status=False,
                definition="Should not persist",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=product.domain_id,
                data_product_owner_id=world.requester.id,
            ),
            world.db,
            world.requester,
        ),
    )
    denied(
        world,
        lambda: service.update_data_product(
            product.id,
            DataProductUpdate(definition="Blocked edit"),
            world.db,
            world.requester,
        ),
    )
    denied(
        world,
        lambda: service.link_asset(product.id, column.id, world.db, world.requester),
    )
    denied(
        world,
        lambda: service.unlink_asset(product.id, table.id, world.db, world.requester),
    )
    denied(
        world,
        lambda: service.link_use_case(
            product.id, world.case.id, world.db, world.requester
        ),
    )
    denied(
        world,
        lambda: service.unlink_use_case(
            product.id, world.case.id, world.db, world.requester
        ),
    )
    denied(
        world,
        lambda: service.delete_data_product(product.id, world.db, world.requester),
    )


@pytest.mark.parametrize("channel", ["api", "mcp", "native_assistant", "steward_ui"])
def test_stale_validation_cannot_publish_through_any_channel(world, channel):
    # A valid receipt obtained while enabled is advisory; the actual write consults the current setting.
    product, _table, _column, document = programmatic_catalog(world)
    preview = publishing.validate_publication(
        PublicationRequest(declaration=document, data_product_id=product.id),
        world.db,
        world.requester,
        programmatic=channel != "steward_ui",
    )
    assert preview.ready_to_publish
    restrict(world, product.domain_id)
    request = PublishRequest(
        declaration=document,
        data_product_id=product.id,
        confirmed=True,
        expected_revision=preview.expected_revision,
    )
    denied(
        world,
        lambda: publishing.publish(request, world.db, world.requester, channel=channel),
    )
    diagnostic = publishing.validate_publication(
        PublicationRequest(declaration=document, data_product_id=product.id),
        world.db,
        world.requester,
        programmatic=channel != "steward_ui",
    )
    assert diagnostic.valid and not diagnostic.ready_to_publish
    assert any(
        issue.code == "DOMAIN_CONTRIBUTION_DISABLED" for issue in diagnostic.warnings
    )


def test_published_edits_new_major_and_ownership_proposals_are_restricted(world):
    # Metadata-only saves, major staging and ownership work cannot advance a published Product while paused.
    product, table, _column, document = catalog(world)
    publish(world, product, document)
    restrict(world, product.domain_id)
    denied(
        world,
        lambda: service.update_data_product(
            product.id,
            DataProductUpdate(definition="Would create a patch release"),
            world.db,
            world.requester,
        ),
    )
    denied(
        world,
        lambda: service.propose_owner_transfer(
            product.id, world.requester.id, world.db, world.requester
        ),
    )
    preview = publishing.validate_ui_publication(
        product.id,
        UiPublicationRequest(
            version="2.0.0", new_major=True, exposed_asset_ids=[table.id]
        ),
        world.db,
        world.requester,
    )
    assert not preview.ready_to_publish
    denied(
        world,
        lambda: publishing.create_ui_major_proposal(
            product.id,
            UiPublicationRequest(
                version="2.0.0",
                new_major=True,
                exposed_asset_ids=[table.id],
                confirmed=True,
                expected_revision=preview.expected_revision,
            ),
            world.db,
            world.requester,
        ),
    )
    # The read evidence remains available without granting edit or publication authority.
    assert (
        publishing.read_release(product.id, "1.0.0", world.db, world.requester).version
        == "1.0.0"
    )
    assert (
        publishing.list_release_history(
            product.id, world.db, world.requester, offset=0, limit=10
        ).total
        == 1
    )


def test_engineer_creation_denial_does_not_consume_idempotency_key(
    world, transport, independent_declaration
):
    # A refused engineering request must leave neither an ownership draft nor a consumed creation receipt.
    product, _table, document, token = independent_declaration
    restrict(world, product.domain_id)
    before = counts(world)
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "paused-creation"}
    response = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": document, "confirmed": True},
    )
    assert (
        response.status_code == 403
        and response.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    )
    assert counts(world) == before
    world.db.delete(world.db.get(DomainFeatureScope, product.domain_id))
    world.db.commit()
    retry = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": document, "confirmed": True},
    )
    assert retry.status_code == 202, retry.text


def test_pending_engineer_major_cannot_complete_ownership_while_disabled(
    world, transport, independent_declaration
):
    # A previously staged declaration must not publish or complete its human task after the setting changes.
    original, _table, document, token = independent_declaration
    created = transport.post(
        "/application/data-products",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "pending-before-pause",
        },
        json={"declaration": document, "confirmed": True},
    )
    assert created.status_code == 202, created.text
    product_id = created.json()["data_product"]["id"]
    restrict(world, original.domain_id)
    before = counts(world)
    login(transport, world.owner)
    response = transport.post(
        f"/data-products/{product_id}/acknowledge-ownership",
        json={"motivation": "I accept responsibility"},
    )
    assert response.status_code == 403, response.text
    assert counts(world) == before
    product = world.db.get(DataProduct, product_id)
    world.db.refresh(product)
    assert (
        not product.ownership_acknowledged and product.current_published_version is None
    )
    assert (
        world.db.scalar(
            select(DataProductOwnershipTask.status).where(
                DataProductOwnershipTask.data_product_id == product_id
            )
        )
        == "pending"
    )
    # Independent engineering reads still expose the staged record and its true pending state.
    transport.cookies.clear()
    read = transport.get(
        f"/application/data-products/{product_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert read.status_code == 200 and read.json()["current_release"] is None


def test_engineer_patch_minor_and_major_writes_recheck_scope(
    world, transport, application_table
):
    # Publication authority on the token does not override a domain restriction after an initial successful release.
    product, _table, document, token = application_table
    headers = {"Authorization": f"Bearer {token}"}
    response = transport.post(
        "/data-product-publications",
        headers=headers,
        json={
            "declaration": document,
            "data_product_id": product.id,
            "confirmed": True,
        },
    )
    assert response.status_code == 201, response.text
    restrict(world, product.domain_id)
    for version in ["1.0.1", "1.1.0", "2.0.0"]:
        proposal = deepcopy(document)
        proposal.pop("id")
        proposal["version"] = version
        before = counts(world)
        request = {
            "declaration": proposal,
            "confirmed": True,
            "expected_current_version": "1.0.0",
        }
        response = transport.put(
            f"/application/data-products/{product.id}", headers=headers, json=request
        )
        assert response.status_code == 403, response.text
        assert counts(world) == before
        diagnostic = transport.post(
            f"/application/data-products/{product.id}/validate",
            headers=headers,
            json={"declaration": proposal, "expected_current_version": "1.0.0"},
        )
        assert diagnostic.status_code == 200, diagnostic.text
        assert diagnostic.json()["ready_to_publish"] is False
    assert (
        transport.get(
            f"/application/data-products/{product.id}", headers=headers
        ).status_code
        == 200
    )
    detail = transport.get(f"/application/data-products/{product.id}", headers=headers)
    assert isinstance(detail.json()["compatibility"], dict)


def test_generic_draft_and_independent_agent_cannot_bypass_restrictions(world):
    # Generic draft allocation and independent agent publication share the same checked contribution boundary.
    product, _table, _column, document = programmatic_catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.commit()
    document["id"] = str(uuid4())
    restrict(world, product.domain_id)
    denied(
        world,
        lambda: publishing.create_draft(
            PublishRequest(declaration=document, confirmed=True),
            world.db,
            world.requester,
        ),
    )
    actor = AgentPrincipal(
        1,
        1,
        "Publisher",
        product.domain_id,
        "lead_data_steward",
        frozenset(
            {
                "data_product_publish",
                "data_product_validate_publication",
                "data_product_publish.nominate_owner",
                "data_product_create_publication_draft",
            }
        ),
    )
    # The human-owner draft is a valid path for this independent agent, but it still cannot allocate records.
    denied(
        world,
        lambda: publishing.create_draft(
            PublishRequest(declaration=document, confirmed=True), world.db, actor
        ),
    )


def test_product_term_links_cannot_be_changed_or_activated_by_term_publication(world):
    # A Term's publication must not activate a Product link that was proposed before Delivery was disabled.
    product, _table, _column, _document = catalog(world)
    glossary = Glossary(
        name="Product context",
        description="",
        domain_id=product.domain_id,
        glossary_owner_id=world.requester.id,
    )
    world.db.add(glossary)
    world.db.flush()
    term = terms.create_term(
        world.db,
        BusinessTermCreate(
            name="Meaning",
            definition="Shared meaning",
            glossary_id=glossary.id,
            business_term_owner_id=world.requester.id,
        ),
        world.requester,
    )
    service.link_business_term(product.id, term.id, world.db, world.requester)
    restrict(world, product.domain_id)
    denied(
        world,
        lambda: service.link_business_term(
            product.id, term.id, world.db, world.requester
        ),
    )
    denied(
        world,
        lambda: service.unlink_business_term(
            product.id, term.id, world.db, world.requester, None
        ),
    )
    denied(
        world,
        lambda: service.restore_business_term_link(
            product.id, term.id, world.db, world.requester, None
        ),
    )
    revision_id = term.working_revision_id
    assert revision_id is not None
    denied(
        world,
        lambda: terms.publish_working_revision(
            world.db, term.id, revision_id, world.requester, term.row_version
        ),
    )
    assert world.db.get(BusinessTerm, term.id).working_revision_id == revision_id
    assert (
        world.db.scalar(
            select(DataProductBusinessTerm.state).where(
                DataProductBusinessTerm.business_term_id == term.id
            )
        )
        == "draft"
    )


def test_domain_moves_check_both_current_and_proposed_domains(world):
    # Moving a draft cannot escape a paused source or introduce Product content into a paused destination.
    product, _table, _column, _document = catalog(world)
    destination = Domain(
        name=uuid4().hex,
        description="Destination",
        functional_owner_id=world.requester.id,
    )
    world.db.add(destination)
    world.db.commit()
    original_domain = product.domain_id
    restrict(world, destination.id)
    denied(
        world,
        lambda: service.update_data_product(
            product.id,
            DataProductUpdate(domain_id=destination.id),
            world.db,
            world.requester,
        ),
    )
    world.db.delete(world.db.get(DomainFeatureScope, destination.id))
    world.db.commit()
    restrict(world, original_domain)
    denied(
        world,
        lambda: service.update_data_product(
            product.id,
            DataProductUpdate(domain_id=destination.id),
            world.db,
            world.requester,
        ),
    )
    assert world.db.get(DataProduct, product.id).domain_id == original_domain


def test_product_metadata_assignments_follow_catalogue_foundation(world):
    # Shared Tag and classification links stay readable while Catalogue foundation is paused.
    product, _table, _column, _document = catalog(world)
    tag = tag_definitions.create_tag(
        world.db, world.requester, TagCreate(name="Product context", slug=uuid4().hex)
    )
    tag_assignments.assign_tag(
        world.db, world.requester, TagEntityType.DATA_PRODUCT, product.id, tag.id
    )
    level = world.db.scalar(select(Classification).limit(1))
    assert level is not None
    classifications = ClassificationService(world.db, world.requester)
    assignment = classifications.assign_classification(
        AssignmentCreate(
            target_type=ClassificationTargetType.DATA_PRODUCT,
            target_id=product.id,
            classification_id=level.id,
        )
    )
    restrict(world, product.domain_id, catalogue_foundation=True)
    denied(
        world,
        lambda: tag_assignments.assign_tag(
            world.db, world.requester, TagEntityType.DATA_PRODUCT, product.id, tag.id
        ),
        group="catalogue_foundation",
    )
    denied(
        world,
        lambda: tag_assignments.remove_tag(
            world.db, world.requester, TagEntityType.DATA_PRODUCT, product.id, tag.id
        ),
        group="catalogue_foundation",
    )
    denied(
        world,
        lambda: classifications.assign_classification(
            AssignmentCreate(
                target_type=ClassificationTargetType.DATA_PRODUCT,
                target_id=product.id,
                classification_id=level.id,
            )
        ),
        group="catalogue_foundation",
    )
    denied(
        world,
        lambda: classifications.update_classification(
            assignment.id,
            AssignmentPatch(classification_id=level.id),
            assignment.row_version,
        ),
        group="catalogue_foundation",
    )
    denied(
        world,
        lambda: classifications.remove_classification(
            assignment.id, assignment.row_version
        ),
        group="catalogue_foundation",
    )
    assert (
        tag_assignments.entity_tags(
            world.db, world.requester, TagEntityType.DATA_PRODUCT, product.id, 0, 10
        ).total
        == 1
    )
    assert (
        classifications.get_effective_classification(
            TargetReference(
                target_type=ClassificationTargetType.DATA_PRODUCT, target_id=product.id
            )
        )
        is not None
    )


def test_human_http_adapters_reject_creation_and_edits_without_hiding_reads(
    world, transport
):
    # Both UI and generic REST adapters use the shared service; denial security receipts are not success mutations.
    product, _table, _column, _document = catalog(world)
    restrict(world, product.domain_id)
    login(transport, world.requester)
    body = {
        "name": "Forbidden",
        "definition": "No persisted content",
        "type": "subject-oriented",
        "update_frequency": "daily",
        "domain_id": product.domain_id,
        "data_product_owner_id": world.requester.id,
        "certification_status": False,
    }
    before = counts(world)
    for path in ["/data-products", "/data-products/ui-creations"]:
        response = transport.post(path, json=body)
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    for path in [
        f"/data-products/{product.id}",
        f"/data-products/{product.id}/ui-updates",
    ]:
        response = transport.put(
            path,
            headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
            json={"definition": "No edited content"},
        )
        assert response.status_code == 403, response.text
    assert counts(world) == before
    assert transport.get(f"/data-products/{product.id}").status_code == 200
    assert transport.get("/data-products").status_code == 200
