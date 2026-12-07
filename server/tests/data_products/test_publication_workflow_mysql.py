"""Publication previews, generated UI declarations and atomic acceptance use real MySQL."""

from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DBAPIError

from app.assets.model import Asset, AssetType
from app.authorization.principal import AgentPrincipal
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import publication_service as publishing
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductFamily,
    DataProductRelease,
)
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublishRequest,
    UiPublicationRequest,
)
from app.data_products.schemas import DataProductOwnershipAcknowledgement
from app.data_products.service import acknowledge_ownership
from app.main import app
from tests.data_products.test_product_publications_mysql import (
    catalog,
    programmatic_catalog,
    publish,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.publication_fixture import complete_fixture_output_inventory


@pytest.mark.parametrize(
    "tool", ["data_product_get_release", "data_product_list_releases"]
)
@pytest.mark.parametrize("denied", ["grant", "domain", None])
def test_agent_release_reads_require_their_own_grant_and_exact_domain(
    world, tool, denied
):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Reader",
        domain_id=product.domain_id + 1 if denied == "domain" else product.domain_id,
        domain_role="reader",
        permissions=frozenset({"data_product_get"} if denied == "grant" else {tool}),
    )

    def read():
        if tool == "data_product_get_release":
            return publishing.read_release(product.id, "1.0.0", world.db, actor)
        return publishing.list_release_history(
            product.id, world.db, actor, offset=0, limit=5
        )

    if denied:
        with pytest.raises(HTTPException) as error:
            read()
        assert error.value.status_code == (404 if denied == "domain" else 403)
    else:
        assert read()


def preview(world, product, doc, **fields):
    return publishing.validate_publication(
        PublicationRequest(declaration=doc, data_product_id=product.id, **fields),
        world.db,
        world.requester,
        programmatic=False,
    )


def test_preview_explains_authorized_references_ownership_and_membership(world):
    product, table, column, doc = catalog(world)
    product.ownership_acknowledged = False
    world.db.flush()
    plan = preview(world, product, doc)
    assert plan.valid and not plan.ready_to_publish and plan.applies_changes
    assert plan.approval_requirements.owner_acknowledgement_required
    assert not plan.approval_requirements.certification_granted
    assert plan.resolved_owner.id == world.owner.id
    assert {item.asset_id for item in plan.resolved_outputs} == {table.id, column.id}
    assert {item.asset_id for item in plan.membership_changes.retain} == {
        table.id,
        column.id,
    }
    assert len(plan.expected_revision) == 64
    assert plan.schema_snapshot_sha256 == publishing.content_hash(
        plan.proposed_schema_snapshot
    )
    assert plan.declaration_sha256 == publishing.content_hash(doc)
    assert plan.expected_current_version is None
    assert any(issue.code == "OWNER_ACKNOWLEDGEMENT" for issue in plan.warnings)
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0


@pytest.mark.parametrize("change", ["metadata", "membership", "catalog", "document"])
def test_database_or_revision_prevents_preview_to_apply_drift_at_the_same_version(
    world, change
):
    product, table, column, doc = catalog(world)
    current_version = None
    if change == "membership":
        current_version = publish(world, product, doc).version
        doc["version"] = "1.0.1"
    world.db.commit()
    plan = preview(world, product, doc, expected_current_version=current_version)
    world.db.commit()
    if change == "metadata":
        product.definition = "Changed after preview"
    elif change == "membership":
        with (
            pytest.raises(
                DBAPIError, match="published_product_asset_removal_forbidden"
            ),
            world.db.begin_nested(),
        ):
            world.db.execute(
                delete(DataProductAsset).where(
                    DataProductAsset.data_product_id == product.id,
                    DataProductAsset.asset_id == column.id,
                )
            )
        assert product.current_published_version == current_version
        return
    elif change == "catalog":
        metadata = column.metadata_json
        assert isinstance(metadata, dict)
        column.metadata_json = {
            **metadata,
            "precision": 11,
            "native_type": "decimal(11,2)",
        }
    else:
        doc["description"]["purpose"] = "Different confirmed proposal"
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        publishing.publish(
            PublishRequest(
                declaration=doc,
                data_product_id=product.id,
                expected_revision=plan.expected_revision,
                expected_current_version=current_version,
                confirmed=True,
            ),
            world.db,
            world.requester,
            channel="steward_ui",
        )
    assert error.value.status_code == 409
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == "PUBLICATION_REVISION_CONFLICT"
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == (
        1 if current_version else 0
    )
    assert (
        world.db.get(DataProduct, product.id).current_published_version
        == current_version
    )
    assert world.db.get(Asset, table.id).product_family_id == product.family_id


def test_exact_retry_is_an_authorized_receipt_not_a_new_plan(world):
    product, _table, _column, doc = programmatic_catalog(world)
    first = publish(world, product, doc, channel="api")
    plan = preview(world, product, doc)
    assert not plan.applies_changes
    assert plan.membership_changes.model_dump() == {
        "claim": [],
        "share": [],
        "retain": [],
        "unlink": [],
    }
    result = publishing.publish(
        PublishRequest(
            declaration=doc,
            data_product_id=product.id,
            expected_revision="0" * 64,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="mcp",
    )
    assert result.id == first.id and result.channel == "api"
    assert result.actor_snapshot == first.actor_snapshot
    assert result.declaration_sha256 == first.declaration_sha256


def test_delayed_owner_acceptance_revalidates_instead_of_publishing(world):
    product, table, _column, doc = catalog(world)
    product.ownership_acknowledged = False
    world.db.commit()
    plan = preview(world, product, doc)
    assert not plan.ready_to_publish
    world.db.commit()
    acknowledge_ownership(
        product.id,
        DataProductOwnershipAcknowledgement(motivation="Accept accountable ownership"),
        world.db,
        world.owner,
    )
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
    table.status = "archived"
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        publishing.publish(
            PublishRequest(
                declaration=doc,
                data_product_id=product.id,
                expected_revision=plan.expected_revision,
                confirmed=True,
            ),
            world.db,
            world.requester,
            channel="steward_ui",
        )
    assert error.value.status_code == 422
    assert (
        TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)["code"]
        == "ASSET_UNAVAILABLE"
    )
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0


def test_ui_generation_is_explicit_preserves_logical_names_and_creation_method(world):
    product, table, column, doc = catalog(world)
    doc["team"]["members"].append(
        {"username": world.requester.username, "role": "contributor"}
    )
    creation_method = product.publication_method
    first = publish(world, product, doc)
    data = UiPublicationRequest(
        version="1.0.1",
        expected_current_version="1.0.0",
        purpose="Clarified Product purpose",
    )
    plan = publishing.validate_ui_publication(
        product.id, data, world.db, world.requester
    )
    request = data.model_copy(
        update={"confirmed": True, "expected_revision": plan.expected_revision}
    )
    result = publishing.publish_ui(product.id, request, world.db, world.requester)
    assert (
        result.declaration_source == "generated_ui"
        and result.original_submitted_yaml is None
    )
    assert result.channel == "steward_ui"
    assert product.publication_method == creation_method
    assert result.declaration["team"] == first.declaration["team"]
    assert result.schema_snapshot == first.schema_snapshot
    elements = result.schema_snapshot["elements"]
    assert isinstance(elements, dict)
    assert set(elements) == {"out/table", "out/id"}
    major = UiPublicationRequest(
        version="2.0.0", new_major=True, exposed_asset_ids=[table.id]
    )
    major_plan = publishing.validate_ui_publication(
        product.id, major, world.db, world.requester
    )
    assert [item.asset_id for item in major_plan.membership_changes.share] == [table.id]
    staged = publishing.create_ui_major_proposal(
        product.id,
        major.model_copy(
            update={
                "confirmed": True,
                "expected_revision": major_plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    entry = world.db.get(DataProduct, staged.id)
    assert (
        entry.predecessor_id == product.id and entry.publication_method == "steward_ui"
    )
    assert {
        row.asset_id
        for row in world.db.scalars(
            select(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    } == {table.id, column.id}
    assert {
        row.asset_id
        for row in world.db.scalars(
            select(DataProductAsset).where(DataProductAsset.data_product_id == entry.id)
        )
    } == {table.id}
    assert not entry.ownership_acknowledged and not entry.certification_status
    acknowledge_ownership(
        entry.id,
        DataProductOwnershipAcknowledgement(
            motivation="Accept ownership for this new interface"
        ),
        world.db,
        world.owner,
    )
    initial = UiPublicationRequest(version="2.0.0")
    initial_plan = publishing.validate_ui_publication(
        entry.id, initial, world.db, world.requester
    )
    second = publishing.publish_ui(
        entry.id,
        initial.model_copy(
            update={
                "confirmed": True,
                "expected_revision": initial_plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    # The explicit predecessor assertion remains valid on later releases of the same major.
    patch = UiPublicationRequest(
        version="2.0.1",
        expected_current_version="2.0.0",
        purpose="Clarified v2 purpose",
    )
    patch_plan = publishing.validate_ui_publication(
        entry.id, patch, world.db, world.requester
    )
    third = publishing.publish_ui(
        entry.id,
        patch.model_copy(
            update={
                "confirmed": True,
                "expected_revision": patch_plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    assert third.version == "2.0.1" and third.predecessor_release_id == second.id


@pytest.mark.parametrize("ids", [[], [-1], "column", "duplicates"])
def test_ui_never_infers_missing_outputs_or_parents(world, ids):
    product, table, column, _doc = catalog(world)
    selection = (
        [column.id]
        if ids == "column"
        else [table.id, table.id]
        if ids == "duplicates"
        else ids
    )
    with pytest.raises((HTTPException, ValueError)):
        publishing.validate_ui_publication(
            product.id,
            UiPublicationRequest(version="1.0.0", exposed_asset_ids=selection),
            world.db,
            world.requester,
        )


def test_table_additions_use_existing_release_validation_and_store_motivation(world):
    kind = "table"
    # Independent outputs retain unchanged column key flags and never expand into child memberships.
    product, table, column, doc = catalog(world)
    column.metadata_json = {**(column.metadata_json or {}), "primary_key": True}
    first = publish(world, product, doc)
    asset_type = world.db.scalar(select(AssetType).where(AssetType.code == kind))
    container = Asset(
        # The additional table shares the publication’s governed Source.
        source_system_id=table.source_system_id,
        asset_type_id=asset_type.id,
        name=f"reporting_{kind}",
        external_qualified_name=f"mysql://publication/{uuid4().hex}/{kind}",
    )
    world.db.add(container)
    world.db.flush()
    complete_fixture_output_inventory(world.db, container)
    data = UiPublicationRequest(
        version="1.0.1",
        expected_current_version="1.0.0",
        exposed_asset_ids=[table.id, column.id, container.id],
        motivation="Extend portfolio reporting.",
    )
    with pytest.raises(HTTPException):
        publishing.validate_ui_publication(product.id, data, world.db, world.requester)
    data.version = "1.1.0"
    preview = publishing.validate_ui_publication(
        product.id, data, world.db, world.requester
    )
    assert preview.comparison.minimum_version_category == "minor"
    assert preview.ready_to_publish
    assert {item.asset_id for item in preview.membership_changes.claim} == {
        container.id
    }
    result = publishing.publish_ui(
        product.id,
        data.model_copy(
            update={
                "confirmed": True,
                "expected_revision": preview.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    reason = {
        "property": "assetChangeMotivation",
        "vendor": "marketplace",
        "value": "Extend portfolio reporting.",
    }
    properties = result.declaration["customProperties"]
    original_properties = first.declaration["customProperties"]
    assert isinstance(properties, list) and reason in properties
    assert isinstance(original_properties, list) and reason not in original_properties
    assert product.name == result.declaration["name"] == first.declaration["name"]
    assert result.declaration["description"] == first.declaration["description"]
    assert {
        row.asset_id
        for row in world.db.scalars(
            select(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    } == {table.id, column.id, container.id}
    with pytest.raises(HTTPException):
        publishing.validate_ui_publication(
            product.id,
            UiPublicationRequest(
                version="1.2.0",
                expected_current_version="1.1.0",
                exposed_asset_ids=[table.id, column.id],
            ),
            world.db,
            world.requester,
        )


@pytest.mark.parametrize("code", ["database", "schema", "column", "view", "collection"])
def test_ui_cannot_add_new_non_table_outputs(world, code):
    # Reject the selection before preparing a declaration or checking schema evidence.
    product, table, _column, _doc = catalog(world, complete_inventory=False)
    kind = world.db.scalar(select(AssetType).where(AssetType.code == code))
    non_table = Asset(
        asset_type_id=kind.id,
        name=f"new_{code}",
        external_qualified_name=f"mysql://publication/{uuid4().hex}/{code}",
    )
    world.db.add(non_table)
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        publishing.ui_declaration(
            product.id,
            UiPublicationRequest(
                version="1.0.0",
                exposed_asset_ids=[table.id, non_table.id],
            ),
            world.db,
            world.requester,
        )
    assert error.value.status_code == 422
    assert "Only table Assets" in error.value.detail


def test_ui_apply_requires_preview_and_confirmation_and_human_session(world):
    product, _table, _column, _doc = catalog(world)
    with pytest.raises(HTTPException):
        publishing.publish_ui(
            product.id,
            UiPublicationRequest(version="1.0.0", confirmed=True),
            world.db,
            world.requester,
        )
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        with TestClient(app) as client:
            denied = client.post(
                f"/data-products/{product.id}/ui-publications/validate",
                json={"version": "1.0.0"},
            )
            assert denied.status_code == 401
            app.dependency_overrides[get_current_user] = lambda: world.requester
            response = client.post(
                f"/data-products/{product.id}/ui-publications/validate",
                json={"version": "1.0.0"},
            )
            assert response.status_code == 200, response.text
            accepted = client.post(
                f"/data-products/{product.id}/ui-publications",
                json={
                    "version": "1.0.0",
                    "confirmed": True,
                    "expected_revision": response.json()["expected_revision"],
                },
            )
            assert accepted.status_code == 201, accepted.text
            assert accepted.json()["declaration_source"] == "generated_ui"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize("new_major", [False, True])
def test_unexpected_failure_rolls_back_product_release_claim_and_membership(
    world, monkeypatch, new_major
):
    # Table outputs reach the injected failure after the new membership is staged.
    product, table, column, doc = catalog(world, expose_columns=False)
    if new_major:
        first = publish(world, product, doc)
        doc = deepcopy(doc)
        doc["version"] = "2.0.0"
        request = PublishRequest(
            declaration=doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        )
    else:
        world.db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id
            )
        )
        doc["id"] = str(uuid4())
        doc["team"]["members"][0]["username"] = world.requester.username
        request = PublishRequest(declaration=doc, confirmed=True)
    world.db.commit()
    counts = {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in (
            DataProduct,
            DataProductFamily,
            DataProductRelease,
            DataProductAsset,
        )
    }
    world.db.commit()

    def fail(*_args, **_kwargs):
        raise RuntimeError("Injected indexing failure after staging publication")

    monkeypatch.setattr(publishing.catalogue, "entities_changed", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        publishing.publish(request, world.db, world.requester, channel="steward_ui")
    assert not world.db.in_transaction()
    assert {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in counts
    } == counts
    assert world.db.get(Asset, table.id).product_family_id == (
        product.family_id if new_major else None
    )
    assert world.db.get(Asset, column.id).product_family_id is None
    if new_major:
        assert (
            publishing.read_release(product.id, "1.0.0", world.db, world.requester).id
            == first.id
        )


def test_ui_exact_retry_preserves_immutable_defaults_after_later_release_and_asset_archival(
    world,
):
    product, table, _column, _doc = catalog(world)
    data = UiPublicationRequest(version="1.0.0")
    plan = publishing.validate_ui_publication(
        product.id, data, world.db, world.requester
    )
    request = data.model_copy(
        update={"confirmed": True, "expected_revision": plan.expected_revision}
    )
    first = publishing.publish_ui(product.id, request, world.db, world.requester)
    later = UiPublicationRequest(
        version="1.0.1", expected_current_version="1.0.0", purpose="Later purpose"
    )
    later_plan = publishing.validate_ui_publication(
        product.id, later, world.db, world.requester
    )
    publishing.publish_ui(
        product.id,
        later.model_copy(
            update={
                "confirmed": True,
                "expected_revision": later_plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    # Archival is the supported non-destructive deletion path for published outputs.
    table.status = "archived"
    world.db.commit()
    retry = publishing.publish_ui(product.id, request, world.db, world.requester)
    assert retry.id == first.id and retry.declaration == first.declaration
    assert product.current_published_version == "1.0.1"
    with pytest.raises(HTTPException) as error:
        publishing.publish_ui(
            product.id,
            request.model_copy(update={"purpose": "Different content"}),
            world.db,
            world.requester,
        )
    assert error.value.status_code == 409


def test_unexpected_draft_failure_rolls_back_nomination_and_claims(world, monkeypatch):
    product, table, _column, doc = programmatic_catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    doc["id"] = str(uuid4())
    world.db.commit()
    counts = {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in (
            DataProduct,
            DataProductFamily,
            DataProductRelease,
            DataProductAsset,
        )
    }
    world.db.commit()

    def fail(*_args, **_kwargs):
        raise RuntimeError("Injected draft failure")

    monkeypatch.setattr(publishing.catalogue, "entities_changed", fail)
    with pytest.raises(RuntimeError, match="Injected draft failure"):
        publishing.create_draft(
            PublishRequest(declaration=doc, confirmed=True), world.db, world.requester
        )
    assert not world.db.in_transaction()
    assert {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in counts
    } == counts
    assert world.db.get(Asset, table.id).product_family_id is None


def test_history_is_bounded_and_full_read_preserves_original_evidence(world):
    product, _table, _column, doc = catalog(world)
    first = publish(world, product, doc)
    doc["version"] = "1.0.1"
    doc["description"]["purpose"] = "Clarified"
    second = publish(world, product, doc, "1.0.0")
    history = publishing.list_release_history(
        product.id, world.db, world.requester, offset=0, limit=1
    )
    assert history.total == 2 and history.items[0].id == second.id
    assert "declaration" not in history.items[0].model_dump()
    full = publishing.read_release(product.id, "1.0.0", world.db, world.requester)
    assert (
        full.declaration == first.declaration
        and full.actor_snapshot == first.actor_snapshot
    )
    with pytest.raises(HTTPException):
        publishing.list_release_history(
            product.id, world.db, world.requester, offset=-1, limit=51
        )
