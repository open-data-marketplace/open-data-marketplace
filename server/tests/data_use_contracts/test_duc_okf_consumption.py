"""OKF consumption uses published bundle roots and the ordinary governed revision flow."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.data_products import publication_service as publication
from app.data_products import service as products
from app.data_products.discovery import discover_data_products
from app.data_products.publication_schemas import UiPublicationRequest
from app.data_products.schemas import DataProductCreate
from app.data_use_contracts import access_request_service, service
from app.data_use_contracts.bundle_scope import validate_bundle_decisions
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
    effective_bundles,
)
from app.data_use_contracts.owner_workflow import (
    BundleAmendmentRequest,
    ConsumerAmendmentRequest,
    OwnerWorkflow,
)
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_service import RevisionService
from app.data_use_contracts.schemas import DataUseContractRequest, ReviewedRequestScope
from tests.data_use_contracts.test_duc_generation_mysql import (
    generated_world as generated_world,
)
from tests.data_use_contracts.test_duc_generation_mysql import pytestmark as pytestmark
from tests.data_use_contracts.test_duc_generation_mysql import request
from tests.data_use_contracts.test_duc_generation_mysql import world as world


@pytest.fixture
def okf_product(generated_world):
    # Publish a volume root and two independent nested directories; marker files never become outputs.
    w = generated_world.world
    actor = w.requester
    actor.role = "admin"
    domain = w.products[0].domain_id
    # Reuse the structured fixture namespace to exercise shared Databricks servers.
    source = generated_world.catalogue.sources[0]
    source.source_type = "unity_catalog"
    asset_types = dict(w.db.execute(select(AssetType.code, AssetType.id)).all())
    contains = w.db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )

    def asset(kind, path, parent=None):
        instance = Asset(
            name=path.rsplit("/", 1)[-1].removeprefix(":volume:"),
            asset_type_id=asset_types[kind],
            source_system_id=source.id,
            status="active",
            external_qualified_name=path,
        )
        w.db.add(instance)
        w.db.flush()
        if parent is not None:
            w.db.add(
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=parent.id,
                    target_asset_id=instance.id,
                )
            )
        return instance

    prefix = f"unity_catalog://{source.code}/prod/customer"
    volume_path = prefix + "/:volume:knowledge"
    nested_path = volume_path + "/nested"
    root_paths = [
        prefix + "/:volume:standalone",
        nested_path + "/finance",
        nested_path + "/training",
    ]
    volume = asset("volume", volume_path)
    nested = asset("directory", nested_path, volume)
    roots = [
        asset("volume", root_paths[0]),
        asset("directory", root_paths[1], nested),
        asset("directory", root_paths[2], nested),
    ]
    for root, path in zip(roots, root_paths, strict=True):
        for marker in ("index.md", "okf-validation.json"):
            asset("file", path + "/" + marker, root)
    w.db.commit()
    return products.create_data_product(
        DataProductCreate(
            name="Knowledge product",
            definition="Fixture published through the normal workflow",
            type="subject-oriented",
            update_frequency="weekly",
            status="published",
            certification_status=False,
            domain_id=domain,
            data_product_owner_id=actor.id,
            data_format="unstructured",
            exposed_asset_ids=[root.id for root in roots],
        ),
        w.db,
        actor,
    )


def test_okf_draft_approval_and_deployment_boundary(generated_world, okf_product):
    w = generated_world.world
    actor = w.requester
    current_id = okf_product.id
    data = request(w).model_copy(update={"data_product_ids": [current_id]})
    preview = service.preview_request_scope(data, w.db, actor)
    assert len(preview.bundles) == 3 and not preview.bindings
    assert {root.kind for root in preview.bundles} == {"volume", "directory"}
    assert {root.release_version for root in preview.bundles} == {"1.0.0"}
    assert all(decision.action == "include" for decision in preview.policies.bundles)
    # Distinct published roots can overlap physically. Conflicting choices must never authorize descendants.
    left, right, third = preview.bundles
    overlapping = [
        left,
        right.model_copy(update={"qualified_name": left.qualified_name + "/nested"}),
        third,
    ]
    for index in (0, 1):
        choices = preview.policies.model_copy(deep=True)
        choices.bundles[index].action = "exclude"
        with pytest.raises(HTTPException) as conflict:
            validate_bundle_decisions(overlapping, choices)
        assert conflict.value.status_code == 422
    preview.policies.bundles[2].action = "exclude"
    data = DataUseContractRequest(
        **data.model_dump(),
        reviewed_scope=ReviewedRequestScope(
            fingerprint=preview.fingerprint, policies=preview.policies
        ),
    )
    draft = access_request_service.prepare(data, uuid4(), w.db, actor)
    with pytest.raises(HTTPException) as incomplete:
        access_request_service.update_draft(
            draft.id,
            data.model_copy(update={"reviewed_scope": None}),
            draft.request_key,
            w.db,
            actor,
        )
    assert incomplete.value.status_code == 422
    w.db.rollback()
    sent = access_request_service.submit(draft.request_key, w.db, actor)
    contract = w.db.get_one(DataUseContract, sent.contract_id)
    # A newer published release must not migrate a submitted request or its owner approval.
    next_release = UiPublicationRequest(
        version="1.0.1",
        expected_current_version="1.0.0",
        name="Revised knowledge product",
    )
    review = publication.validate_ui_publication(current_id, next_release, w.db, actor)
    publication.publish_ui(
        current_id,
        next_release.model_copy(
            update={"expected_revision": review.expected_revision, "confirmed": True}
        ),
        w.db,
        actor,
    )
    latest = service.preview_request_scope(
        request(w).model_copy(update={"data_product_ids": [current_id]}), w.db, actor
    )
    assert {root.release_version for root in latest.bundles} == {"1.0.1"}
    flow = OwnerWorkflow(w.db, actor, get_revision_runtime())
    approval = flow.scope(contract.id, current_id)
    viewer = RevisionService(w.db, actor, get_revision_runtime())
    revision = viewer.pointer(contract.id, False, True)
    assert {root.release_version for root in revision.bundles} == {"1.0.0"}
    assert revision.policies is not None
    assert [row.action for row in revision.requester_bundle_decisions] == [
        "include",
        "include",
        "exclude",
    ]
    original = revision.policies
    expanded = original.model_copy(deep=True)
    expanded.bundles[-1].action = "include"

    def decide(policies):
        return flow.decision(
            contract.id,
            current_id,
            policies=policies,
            key=uuid4(),
            decision="approved",
            expected_revision_id=approval.revision_id,
            expected_scope_hash=approval.scope_hash,
            reason="Reviewed",
            addendum_reason="Minimize access",
        )

    with pytest.raises(HTTPException) as unauthorized:
        decide(expanded)
    assert unauthorized.value.status_code == 403
    minimized = original.model_copy(deep=True)
    minimized.bundles[1].action = "exclude"
    decide(minimized)
    assert (
        contract.deployment_state == "blocked"
        and contract.implemented_revision_id is None
    )
    final = viewer.pointer(contract.id, True, True)
    assert final.odcs_document is not None
    extension = ContractScope.model_validate(
        custom_value(final.odcs_document, SCOPE_PROPERTY)
    )
    assert isinstance(final.odcs_document["schema"], list)
    assert all(
        isinstance(item, dict) and "properties" not in item
        for item in final.odcs_document["schema"]
    )
    assert [row.bundle_asset_id for row in extension.effective_bundles] == [
        preview.bundles[0].bundle_asset_id
    ]
    assert [row.action for row in final.requester_bundle_decisions] == [
        "include",
        "include",
        "exclude",
    ]

    assert extension.extension_version == 2
    assert all(
        root.location and root.inclusion_scope == "recursive"
        for root in extension.bundles
    )
    assert final.odcs_yaml is not None
    original_yaml = final.odcs_yaml
    assert final.policies is not None
    edited = final.policies.model_copy(deep=True)
    edited.bundles[-1].action = "include"
    pending = flow.amend_bundles(
        contract.id,
        BundleAmendmentRequest(
            expected_revision_id=final.id,
            idempotency_key=uuid4(),
            bundles=edited.bundles,
            reason="The original requester now needs another complete bundle",
        ),
    )
    assert contract.status == "proposed" and contract.effective_revision_id == final.id
    approval = flow.scope(contract.id, current_id)
    flow.decision(
        contract.id,
        current_id,
        decision="approved",
        expected_revision_id=pending.id,
        expected_scope_hash=approval.scope_hash,
        key=uuid4(),
        reason="Approved amended purpose",
    )
    amended = viewer.pointer(contract.id, True, True)
    assert amended.odcs_document is not None
    amended_scope = ContractScope.model_validate(
        custom_value(amended.odcs_document, SCOPE_PROPERTY)
    )
    assert len(amended_scope.effective_bundles) == 2
    assert (
        viewer.detail(contract.id, final.id, include_document=True).odcs_yaml
        == original_yaml
    )

    # The full amendment explicitly binds the newer publication and leaves the old effective revision in place.
    current_row = w.db.get_one(DataUseContractRevision, amended.id)
    proposal = flow._proposal(current_row)
    scope = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    scope.bundles = latest.bundles
    scope.product_releases[0].release_id = latest.bundles[0].release_id
    scope.product_releases[0].version = "1.0.1"
    scope.effective_bundles = effective_bundles(scope)
    properties = proposal.odcs_document["customProperties"]
    assert isinstance(properties, list)
    entry = next(
        item
        for item in properties
        if isinstance(item, dict) and item.get("property") == SCOPE_PROPERTY
    )
    assert isinstance(entry, dict)
    entry["value"] = scope.model_dump(mode="json")
    proposal.odcs_document["schema"] = latest.odcs_document["schema"]
    proposal.change_summary = "Use the newly published bundle release"
    refreshed = flow.amendment(
        contract.id,
        ConsumerAmendmentRequest(**proposal.model_dump(), idempotency_key=uuid4()),
    )
    assert contract.effective_revision_id == amended.id
    assert {root.release_version for root in refreshed.bundles} == {"1.0.1"}
    assert any(
        change.change_type == "bundle_binding_changed"
        for product in refreshed.product_changes
        for change in product.changes
    )


def test_mixed_request_keeps_structured_projection(generated_world, okf_product):
    w = generated_world.world
    data = request(w, one=True)
    data.data_product_ids.append(okf_product.id)
    preview = service.preview_request_scope(data, w.db, w.requester)
    assert len(preview.bundles) == 3 and preview.bindings
    actions = preview.policies.model_copy(deep=True)
    actions.bundles[0].action = "exclude"
    data = DataUseContractRequest(
        **data.model_dump(),
        reviewed_scope=ReviewedRequestScope(
            fingerprint=preview.fingerprint, policies=actions
        ),
    )
    contract = service.create_data_use_contract(data, w.db, w.requester)
    row = RevisionService(w.db, w.requester, get_revision_runtime()).pointer(
        contract.id, False, True
    )
    assert row.odcs_document is not None
    location = preview.bundles[0].location
    servers = row.odcs_document["servers"]
    assert location is not None and isinstance(servers, list)
    assert (
        sum(
            1
            for value in servers
            if isinstance(value, dict)
            and value.get("server") == location.server_reference
        )
        == 1
    )
    scope = ContractScope.model_validate(
        custom_value(row.odcs_document, SCOPE_PROPERTY)
    )
    assert len(scope.effective_bundles) == 2 and scope.effective_access
    assert {table.data_product_id for table in scope.effective_access} == {
        w.products[0].id
    }


def test_consumption_discovery_filters_formats_before_pagination(
    generated_world, okf_product
):
    w = generated_world.world
    domain_ids = [okf_product.domain_id]
    default = discover_data_products(w.db, domain_ids=domain_ids, for_consumption=True)
    by_format = {row.id: row.data_format for row in default.items}
    assert by_format[okf_product.id] == "unstructured"
    assert by_format[w.products[0].id] == "structured"
    first = discover_data_products(
        w.db,
        data_format="unstructured",
        domain_ids=domain_ids,
        search="Knowledge product",
        for_consumption=True,
        limit=1,
    )
    # Counts and paging operate on the complete format-filtered result.
    assert first.total == 1 and [row.id for row in first.items] == [okf_product.id]
    last = discover_data_products(
        w.db,
        data_format="unstructured",
        domain_ids=domain_ids,
        search="Knowledge product",
        for_consumption=True,
        limit=1,
        offset=1,
    )
    assert last.total == 1 and not last.items
    assert (
        discover_data_products(
            w.db, search="Knowledge product", data_format="structured"
        ).total
        == 0
    )
