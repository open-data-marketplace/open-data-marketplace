"""Immutable receipts and shared physical schema checks use the real MySQL catalog."""

import json
from copy import deepcopy

import pytest
from fastapi import HTTPException
from psycopg.errors import UniqueViolation
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.assets.model import Asset
from app.data_products import publication_service as publishing
from app.data_products import service
from app.data_products.model import DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import (
    CompatibilityReport,
    PublicationRequest,
    PublishRequest,
    ReleaseProvenance,
    ReleaseResponse,
    UiPublicationRequest,
)
from app.data_products.schemas import DataProductUpdate, DataProductWrite
from tests.data_products.test_product_publications_mysql import catalog as human_catalog
from tests.data_products.test_product_publications_mysql import (
    programmatic_catalog as catalog,
)
from tests.data_products.test_product_publications_mysql import publish as publish_human
from tests.data_products.test_product_publications_mysql import (
    publish_programmatic as publish,
)
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence
from tests.publication_fixture import complete_fixture_output_inventory

world = persistence.world
pytestmark = persistence.pytestmark


@pytest.mark.parametrize("channel", ["steward_ui", "ui_form", "api"])
@pytest.mark.parametrize("schema_state", ["historical_shallow", "incomplete", "drift"])
def test_metadata_edits_preserve_schema_without_revalidating_it(
    world, monkeypatch, channel, schema_state
):
    product, _table, column, doc = catalog(world)
    original_snapshot = publishing.schema_snapshot
    with monkeypatch.context() as legacy:
        if schema_state == "historical_shallow":
            legacy.setattr(
                publishing,
                "schema_snapshot",
                lambda *args, **kwargs: original_snapshot(
                    *args, **{**kwargs, "expand_columns": False}
                ),
            )
        first = publish(
            world,
            product,
            doc,
            channel="steward_ui" if channel == "ui_form" else channel,
        )
    frozen = deepcopy(first.schema_snapshot)
    column.metadata_json = (
        {}
        if schema_state == "incomplete"
        else {**(column.metadata_json or {}), "native_type": "varchar(64)"}
    )
    world.db.flush()

    def unexpected_schema_validation(*args, **kwargs):
        pytest.fail("A metadata-only edit must not validate or refresh the schema")

    for operation in (
        "schema_snapshot",
        "validate_schema_evidence",
        "check_shared_interfaces",
        "compare_release",
    ):
        monkeypatch.setattr(publishing, operation, unexpected_schema_validation)

    if channel == "ui_form":
        state = DataProductUpdate.model_validate(
            {
                **{
                    field: getattr(product, field)
                    for field in DataProductWrite.model_fields
                },
                "name": "Corrected Product name",
                "definition": "Corrected business purpose",
            }
        )
        service.update_data_product(product.id, state, world.db, world.requester)
        release = ReleaseResponse.model_validate(
            publishing.read_release(product.id, "1.0.1", world.db, world.requester)
        )
    elif channel == "steward_ui":
        request = UiPublicationRequest(
            version="1.0.1",
            expected_current_version="1.0.0",
            name="Corrected Product name",
            purpose="Corrected business purpose",
        )
        validation = publishing.validate_ui_publication(
            product.id, request, world.db, world.requester
        )
        release = publishing.publish_ui(
            product.id,
            request.model_copy(
                update={
                    "confirmed": True,
                    "expected_revision": validation.expected_revision,
                }
            ),
            world.db,
            world.requester,
        )
    else:
        revised = deepcopy(doc)
        revised.update({"version": "1.0.1", "name": "Corrected Product name"})
        revised["description"]["purpose"] = "Corrected business purpose"
        release = publish(world, product, revised, "1.0.0")

    assert product.name == "Corrected Product name"
    assert product.definition == "Corrected business purpose"
    assert release.schema_snapshot == first.schema_snapshot == frozen
    assert release.schema_snapshot_sha256 == first.schema_snapshot_sha256
    assert release.comparison is not None and release.comparison.permitted
    assert release.comparison.minimum_version_category == "patch"
    assert release.comparison.interface_compatibility == "unproven"
    assert any(
        warning.code == "SCHEMA_COMPATIBILITY_NOT_ASSESSED"
        for warning in release.comparison.warnings
    )
    assert product.current_published_version == "1.0.1"


def error_report(error: HTTPException) -> CompatibilityReport:
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.detail)
    assert "comparison" in detail, detail
    return CompatibilityReport.model_validate(detail["comparison"])


def major_request(product, declaration):
    return PublishRequest(
        declaration=declaration,
        family_id=product.family_id,
        predecessor_id=product.id,
        confirmed=True,
    )


def test_authorized_yaml_json_retries_retain_original_receipt_after_later_release_and_drift(
    world,
):
    product, _table, column, original = catalog(world)
    first = publish(world, product, original)
    assert (
        first.comparison is not None and first.comparison.requested_release == "1.0.0"
    )
    patch_doc = deepcopy(original)
    patch_doc["version"] = "1.0.1"
    patch_doc["description"]["purpose"] = "New purpose"
    patch = publish(world, product, patch_doc, "1.0.0")
    assert column.metadata_json is not None
    column.metadata_json = {**column.metadata_json, "scale": 3}
    world.owner.role = "admin"
    world.db.flush()
    retry = publishing.publish(
        PublishRequest(
            declaration=json.dumps(original, sort_keys=True, indent=2),
            data_product_id=product.id,
            expected_current_version="1.0.0",
            confirmed=True,
        ),
        world.db,
        world.owner,
        channel="mcp",
    )
    assert retry.id == first.id and retry.channel == "api"
    assert retry.actor_user_id == world.requester.id
    assert retry.schema_snapshot == first.schema_snapshot
    assert product.current_published_version == "1.0.1"
    assert (
        product.current_published_release is not None
        and product.current_published_release.id == patch.id
    )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == product.id)
        )
        == 2
    )
    catalog_metadata = column.metadata_json
    assert catalog_metadata is not None and catalog_metadata["scale"] == 3
    preview = publishing.validate_publication(
        PublicationRequest(declaration=original, data_product_id=product.id),
        world.db,
        world.owner,
    )
    assert preview.existing_release_id == first.id and preview.advisory


@pytest.mark.parametrize(
    "failure", ["content", "provenance", "disabled_publisher", "disabled_owner"]
)
def test_retries_are_exact_and_reauthorized(world, failure):
    product, _table, _column, doc = catalog(world)
    first = publish(world, product, doc)
    if failure == "content":
        doc["description"]["purpose"] = "Not the immutable content"
    elif failure == "disabled_publisher":
        world.requester.is_disabled = True
    elif failure == "disabled_owner":
        world.owner.is_disabled = True
    world.db.flush()
    with pytest.raises(HTTPException) as caught:
        publishing.publish(
            PublishRequest(declaration=doc, data_product_id=product.id, confirmed=True),
            world.db,
            world.requester,
            channel="api",
            provenance=ReleaseProvenance(run="different")
            if failure == "provenance"
            else None,
        )
    if failure in ("content", "provenance"):
        assert caught.value.status_code == 409
        report = error_report(caught.value)
        assert not report.permitted and report.compared_release is not None
        assert report.compared_release.id == first.id
        assert any(
            issue.code == "VERSION_CONTENT_CONFLICT" for issue in report.blockers
        )
    else:
        assert caught.value.status_code in (401, 422)


def test_major_can_omit_an_interface_column_without_unlinking_or_deleting_the_predecessors_column(
    world,
):
    product, table, column, doc = human_catalog(world)
    first = publish_human(world, product, doc)
    next_doc = deepcopy(doc)
    next_doc["version"] = "2.0.0"
    next_doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop()
    major = publishing.publish(
        major_request(product, next_doc), world.db, world.requester, channel="api"
    )
    assert major.comparison is not None and major.comparison.permitted
    assert major.comparison.minimum_version_category == "major"
    sibling = major.comparison.affected_sibling_majors[0]
    assert (
        sibling.data_product_id == product.id
        and not sibling.blockers
        and not sibling.changes
    )
    assert sibling.shared_asset_ids == [table.id]
    assert any(
        issue.code == "SHARED_PHYSICAL_SCHEMA" for issue in major.comparison.warnings
    )
    assert set(
        world.db.scalars(
            select(DataProductAsset.data_product_id).where(
                DataProductAsset.asset_id == column.id
            )
        )
    ) == {product.id}
    assert set(
        world.db.scalars(
            select(DataProductAsset.data_product_id).where(
                DataProductAsset.asset_id == table.id
            )
        )
    ) == {product.id, major.data_product_id}
    assert world.db.get(Asset, column.id) is column
    assert (
        world.db.get(DataProductRelease, first.id).schema_snapshot
        == first.schema_snapshot
    )
    assert {link.data_product_id for link in world.contract.data_products} == {
        item.id for item in world.products
    }
    retry = publishing.publish(
        major_request(product, next_doc),
        world.db,
        world.requester,
        channel="native_assistant",
    )
    assert retry.id == major.id and retry.channel == "api"


@pytest.mark.parametrize(
    "drift",
    [
        "type",
        "deleted_column",
        "archived_column",
        "renamed_column",
        "containment_removed",
    ],
)
def test_omitting_a_v2_column_does_not_authorize_known_physical_damage_to_v1(
    world, drift
):
    product, _table, column, doc = human_catalog(world)
    first = publish_human(world, product, doc)
    if drift == "type":
        assert column.metadata_json is not None
        column.metadata_json = {**column.metadata_json, "native_type": "varchar(50)"}
    elif drift == "deleted_column":
        # Published dependencies cannot be physically removed by an administrative operation.
        with (
            pytest.raises(
                DBAPIError, match="published_product_asset_removal_forbidden"
            ),
            world.db.begin_nested(),
        ):
            world.db.execute(delete(Asset).where(Asset.id == column.id))
        assert world.db.get(Asset, column.id) is column
        return
    elif drift == "archived_column":
        column.status = "archived"
    elif drift == "renamed_column":
        column.name = "renamed"
    else:
        from app.assets.model import AssetRelationship

        world.db.execute(
            delete(AssetRelationship).where(
                AssetRelationship.target_asset_id == column.id
            )
        )
        complete_fixture_output_inventory(world.db, _table, allow_empty=True)
    world.db.flush()
    next_doc = deepcopy(doc)
    next_doc["version"] = "2.0.0"
    next_doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop()
    with pytest.raises(HTTPException) as caught:
        publishing.publish(
            major_request(product, next_doc), world.db, world.requester, channel="api"
        )
    assert caught.value.status_code == 422
    if drift == "containment_removed":
        # A published Column with no eligible parent fails structural validation before comparison.
        detail = TypeAdapter(dict[str, JsonValue]).validate_python(caught.value.detail)
        assert detail["code"] == "ASSET_CONTAINMENT"
        assert (
            world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 1
        )
    else:
        report = error_report(caught.value)
        assert (
            not report.permitted
            and report.compared_release is not None
            and report.compared_release.id == first.id
        )
        assert any(
            issue.code == "SHARED_INTERFACE_CONFLICT" for issue in report.blockers
        )
        assert any(
            item.category == "breaking" and item.scope == "catalog_evidence"
            for item in report.affected_sibling_majors[0].changes
        )
    assert (
        product.current_published_release is not None
        and product.current_published_release.id == first.id
    )


def test_newly_discovered_constraint_metadata_remains_unproven_and_major_reports_the_limitation(
    world,
):
    product, table, _column, doc = catalog(world)
    assert table.metadata_json is not None
    incomplete = deepcopy(table.metadata_json)
    incomplete.pop("constraints")
    table.metadata_json = incomplete
    world.db.flush()
    first = publish(world, product, doc)
    assert first.comparison is not None
    # Unsupported constraint discovery does not itself invalidate the original supported interface.
    assert not any(
        issue.code == "COMPATIBILITY_UNPROVEN" for issue in first.comparison.warnings
    )
    table.metadata_json = {**incomplete, "constraints": []}
    world.db.commit()
    patch_doc = {**doc, "version": "1.0.1"}
    with pytest.raises(HTTPException) as caught:
        publish(world, product, patch_doc, "1.0.0")
    assert error_report(caught.value).interface_compatibility == "unproven"
    major = publishing.publish(
        major_request(product, {**doc, "version": "2.0.0"}),
        world.db,
        world.requester,
        channel="api",
    )
    assert major.comparison is not None and major.comparison.permitted
    assert major.comparison.interface_compatibility == "unproven"
    assert major.comparison.physical_runtime_compatibility == "not_established"


def test_release_comparison_is_exposed_by_read_receipts_and_not_reconstructed_from_live_assets(
    world,
):
    product, _table, column, doc = catalog(world)
    first = publish(world, product, doc)
    assert column.metadata_json is not None
    column.metadata_json = {**column.metadata_json, "data_quality": {"score": 20}}
    world.db.flush()
    patch = publish(world, product, {**doc, "version": "1.0.1"}, "1.0.0")
    assert patch.comparison is not None and patch.comparison.permitted
    assert not patch.comparison.changes
    assert (
        patch.comparison.compared_release is not None
        and patch.comparison.compared_release.id == first.id
    )

    assert (
        ReleaseResponse.model_validate(
            publishing.read_release(product.id, "1.0.1", world.db, world.requester)
        ).comparison
        == patch.comparison
    )


def test_historical_retry_preserves_archival_and_all_published_memberships(world):
    product, table, column, doc = human_catalog(world)
    first = publish_human(world, product, doc)
    column_id = column.id
    # Re-reading a historical receipt does not reactivate an archived output.
    column.status = "archived"
    world.db.flush()
    retry = publish_human(world, product, doc)
    assert retry.id == first.id and retry.schema_snapshot == first.schema_snapshot
    assert world.db.get(Asset, column_id).status == "archived"
    assert list(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == [table.id, column.id]


@pytest.mark.parametrize("has_receipt", [True, False])
def test_duplicate_key_recovery_returns_only_an_actual_authorized_receipt(
    world, monkeypatch, has_receipt
):
    product, _table, _column, doc = catalog(world)
    first = publish(world, product, doc) if has_receipt else None
    world.db.commit()
    flush = world.db.flush
    injected = False

    def duplicate_once(objects=None):
        nonlocal injected
        # Only a staged release INSERT can lose its unique-key race; empty/read autoflushes cannot.
        if not injected and any(
            isinstance(row, DataProductRelease) for row in world.db.new
        ):
            injected = True
            raise IntegrityError("INSERT", None, UniqueViolation("duplicate release"))
        return flush(objects)

    monkeypatch.setattr(world.db, "flush", duplicate_once)
    if first is not None:
        assert publish(world, product, doc).id == first.id
    else:
        with pytest.raises(HTTPException) as caught:
            publish(world, product, doc)
        assert caught.value.status_code == 409
        assert injected
        assert (
            world.db.scalar(
                select(func.count())
                .select_from(DataProductRelease)
                .where(DataProductRelease.data_product_id == product.id)
            )
            == 0
        )
