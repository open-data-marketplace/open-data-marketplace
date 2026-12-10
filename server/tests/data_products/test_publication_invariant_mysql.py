"""The unified publication boundary is enforced by the real application and MySQL."""

from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.assets.model import Asset
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import detail_service, publication_service, service
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.odps_validation import parse_declaration
from app.data_products.publication_schemas import PublishRequest, UiPublicationRequest
from app.data_products.release_compatibility import snapshot_asset_ids
from app.data_products.schemas import DataProductCreate, DataProductUpdate
from app.main import app
from scripts.ui_product_fixtures import create_ui_product
from tests.data_products.test_product_publications_mysql import (
    catalog,
    programmatic_catalog,
    publish,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.publication_fixture import complete_fixture_output_inventory


@pytest.mark.parametrize("name", ["table", "same/" + "n" * 250])
def test_generated_duplicate_output_names_remain_unique_and_stable(world, name):
    product, table, column, _doc = catalog(world)
    qualified_name = table.external_qualified_name
    assert qualified_name is not None
    table.name = name
    peer = Asset(
        name=name,
        asset_type_id=table.asset_type_id,
        # Schema-name variants remain outputs of the same governed Source.
        source_system_id=table.source_system_id,
        external_qualified_name=qualified_name + "/peer",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(peer)
    world.db.flush()
    complete_fixture_output_inventory(world.db, peer)
    world.db.add(DataProductAsset(data_product_id=product.id, asset_id=peer.id))
    world.db.flush()
    service.update_data_product(
        product.id, DataProductUpdate(status="published"), world.db, world.requester
    )
    first = publication_service.read_release(
        product.id, "1.0.0", world.db, world.requester
    )
    assert snapshot_asset_ids(first.schema_snapshot) == {table.id, column.id, peer.id}
    extra = Asset(
        name=name,
        asset_type_id=table.asset_type_id,
        # Schema-name variants remain outputs of the same governed Source.
        source_system_id=table.source_system_id,
        external_qualified_name=qualified_name + "/extra",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(extra)
    world.db.flush()
    complete_fixture_output_inventory(world.db, extra)
    request = UiPublicationRequest(
        exposed_asset_ids=[table.id, column.id, peer.id, extra.id],
        version="1.1.0",
        expected_current_version="1.0.0",
    )
    preview = publication_service.validate_ui_publication(
        product.id, request, world.db, world.requester
    )
    publication_service.publish_ui(
        product.id,
        request.model_copy(
            update={
                "confirmed": True,
                "expected_revision": preview.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    next_release = publication_service.read_release(
        product.id, "1.1.0", world.db, world.requester
    )
    before, after = (
        first.schema_snapshot["elements"],
        next_release.schema_snapshot["elements"],
    )
    assert isinstance(before, dict) and isinstance(after, dict)
    for path, element in before.items():
        assert isinstance(element, dict)
        current = after[path]
        assert isinstance(current, dict) and current["asset_id"] == element["asset_id"]
    assert snapshot_asset_ids(next_release.schema_snapshot) == {
        table.id,
        column.id,
        peer.id,
        extra.id,
    }


def test_administrative_ui_fixtures_create_real_releases(world):
    product, _table, _column, _doc = catalog(world)
    saved = create_ui_product(
        DataProductCreate(
            name="Synthetic governed Product",
            definition="A disposable but formally validated UI fixture.",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=product.domain_id,
            data_product_owner_id=world.requester.id,
            certification_status=True,
        ),
        world.db,
        world.requester,
        world.requester,
    )
    world.db.commit()
    release = publication_service.read_release(
        saved.id, "1.0.0", world.db, world.requester
    )
    assert saved.status == "published" and saved.ownership_acknowledged
    assert release.validation_report["valid"] is True
    assert len(snapshot_asset_ids(release.schema_snapshot)) == 1
    elements = release.schema_snapshot["elements"]
    assert isinstance(elements, dict) and len(elements) == 2
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductAsset)
            .where(DataProductAsset.data_product_id == saved.id)
        )
        == 1
    )


def test_administrative_publication_permission_failure_rolls_back_new_product(world):
    product, _table, _column, _doc = catalog(world)
    world.db.commit()
    count = world.db.scalar(select(func.count()).select_from(DataProduct))
    with pytest.raises(HTTPException) as failure:
        create_ui_product(
            DataProductCreate(
                name="Rejected fixture",
                definition="No partial Product survives a denied publication.",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=product.domain_id,
                data_product_owner_id=world.requester.id,
                certification_status=True,
            ),
            world.db,
            world.requester,
            world.owner,
        )
    assert failure.value.status_code == 403
    world.db.commit()
    assert world.db.scalar(select(func.count()).select_from(DataProduct)) == count


def changes(product, **fields):
    return DataProductUpdate.model_validate(
        {
            "name": product.name,
            "definition": product.definition,
            "type": product.type,
            "update_frequency": product.update_frequency,
            "domain_id": product.domain_id,
            "data_product_owner_id": product.data_product_owner_id,
            "certification_status": product.certification_status,
            "icon": product.icon,
            **fields,
        }
    )


def test_ui_status_save_builds_valid_immutable_declaration_from_saved_state(world):
    product, table, column, _doc = catalog(world)
    product.status = "build"
    world.db.flush()
    saved = service.update_data_product(
        product.id,
        changes(
            product,
            name="Authoritative title",
            definition="Authoritative purpose",
            status="published",
        ),
        world.db,
        world.requester,
    )
    assert saved.status == "published"
    assert saved.current_published_version == "1.0.0"
    release = publication_service.read_release(
        product.id, "1.0.0", world.db, world.requester
    )
    yaml = detail_service.release_yaml(product.id, "1.0.0", world.db, world.requester)
    assert yaml.generated and yaml.yaml_text
    assert parse_declaration(yaml.yaml_text) == release.declaration
    assert release.declaration["name"] == "Authoritative title"
    assert release.declaration["description"] == {"purpose": "Authoritative purpose"}
    assert release.declaration_source == "generated_ui"
    assert release.original_submitted_yaml is None
    owner = release.resolved_references["owner"]
    assert isinstance(owner, dict) and owner["id"] == product.data_product_owner_id
    assert snapshot_asset_ids(release.schema_snapshot) == {table.id, column.id}
    assert release.validation_report["valid"] is True
    assert release.channel == "steward_ui"
    assert release.actor_user_id == world.requester.id
    assert product.publication_method == "steward_ui"


def test_unpublished_edits_and_omitted_status_do_not_create_release(world):
    product, _table, _column, _doc = catalog(world)
    product.status = "design"
    world.db.flush()
    service.update_data_product(
        product.id,
        changes(product, definition="Working design"),
        world.db,
        world.requester,
    )
    assert product.status == "design"
    assert product.current_published_version is None
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == product.id)
        )
        == 0
    )


@pytest.mark.parametrize("channel", ["api", "mcp", "native_assistant"])
@pytest.mark.parametrize("explicit", [False, True])
def test_programmatic_default_preserves_submitted_yaml_and_creation_identity(
    world, channel, explicit
):
    import yaml

    product, _table, _column, doc = programmatic_catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.flush()
    doc["id"] = str(uuid4())
    doc["team"]["members"][0]["username"] = world.requester.username
    original = "# Publisher formatting is evidence\r\n" + yaml.safe_dump(
        doc, sort_keys=False
    ).replace("\n", "\r\n")
    if explicit:
        # Marketplace status is not accepted even when it names the operation's fixed outcome.
        with pytest.raises(ValidationError):
            PublishRequest.model_validate(
                {"declaration": original, "confirmed": True, "status": "published"}
            )
    request = PublishRequest(declaration=original, confirmed=True)
    release = publication_service.publish(
        request, world.db, world.requester, channel=channel
    )
    saved = world.db.get(DataProduct, release.data_product_id)
    assert saved.status == "published" and saved.current_published_version == "1.0.0"
    assert saved.publication_method == "programmatic"
    assert release.original_submitted_yaml == original
    assert release.declaration_source == "submitted_yaml"
    assert release.channel == channel
    assert release.resolved_references["owner"] is not None


def test_rest_partial_update_preserves_a_draft_and_returns_stable_transition_error(
    world,
):
    product, _table, _column, doc = catalog(world)
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as client:
            edited = client.put(f"/data-products/{product.id}", json={"icon": "chart"})
            assert edited.status_code == 200
            assert edited.json()["status"] == "ideation"
            assert edited.json()["current_published_version"] is None
            first = publish(world, product, doc)
            denied = client.put(
                f"/data-products/{product.id}", json={"status": "build"}
            )
            assert denied.status_code == 422
            denied = client.put(
                f"/data-products/{product.id}/ui-updates",
                headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                json={"status": "build"},
            )
            assert denied.status_code == 409
            assert denied.json()["detail"]["code"] == "PRODUCT_STATUS_TRANSITION"
            assert product.current_published_version == first.version
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("explicit", [False, True])
def test_rest_creation_default_and_explicit_publication_share_the_invariant(
    world, explicit
):
    product, table, column, _doc = catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.flush()
    payload = changes(product, data_product_owner_id=world.requester.id).model_dump(
        exclude={"status", "publication_version", "clear_assets_for_format_change"},
        exclude_none=True,
    )
    payload["exposed_asset_ids"] = [table.id]
    if explicit:
        payload["status"] = "published"
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as client:
            response = client.post("/data-products", json=payload)
            if explicit:
                assert response.status_code == 422
                payload.pop("status")
                response = client.post("/data-products", json=payload)
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201, response.text
    saved = response.json()
    assert (
        saved["status"] == "published" and saved["current_published_version"] == "1.0.0"
    )
    assert publication_service.read_release(
        saved["id"], "1.0.0", world.db, world.requester
    ).validation_report["valid"]


@pytest.mark.parametrize("status", ["ideation", "design", "build"])
def test_explicit_unpublished_creation_requires_no_declaration(world, status):
    world.requester.role = "admin"
    product = world.products[1]
    saved = service.create_data_product(
        DataProductCreate.model_validate(
            changes(product, status=status).model_dump(
                exclude={"publication_version", "clear_assets_for_format_change"},
                exclude_none=True,
            )
        ),
        world.db,
        world.requester,
    )
    assert saved.status == status and saved.current_published_version is None
    assert (
        world.db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == saved.id
            )
        )
        is None
    )


@pytest.mark.parametrize("start", ["published", "contained", "retired"])
@pytest.mark.parametrize("target", ["ideation", "design", "build"])
def test_publication_history_prevents_downgrade_after_forward_lifecycle(
    world, start, target
):
    product, _table, _column, doc = catalog(world)
    first = publish(world, product, doc)
    if start != "published":
        service.update_data_product(
            product.id, changes(product, status=start), world.db, world.requester
        )
    with pytest.raises(HTTPException) as error:
        service.update_data_product(
            product.id, changes(product, status=target), world.db, world.requester
        )
    assert error.value.status_code == 409
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == "PRODUCT_STATUS_TRANSITION"
    world.db.refresh(product)
    assert (
        product.status == start and product.current_published_version == first.version
    )


@pytest.mark.parametrize("start", ["contained", "retired"])
def test_release_publication_cannot_reactivate_a_forward_lifecycle(world, start):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    service.update_data_product(
        product.id, changes(product, status=start), world.db, world.requester
    )
    doc["version"] = "1.0.1"
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc, expected="1.0.0")
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == "PRODUCT_STATUS_TRANSITION"
    assert product.status == start and product.current_published_version == "1.0.0"


def test_published_ui_edit_creates_next_release_and_preserves_old_yaml_and_snapshot(
    world,
):
    product, _table, _column, doc = catalog(world)
    first = publish(world, product, doc)
    first_yaml = detail_service.release_yaml(
        product.id, first.version, world.db, world.requester
    ).yaml_text
    first_snapshot = deepcopy(first.schema_snapshot)
    saved = service.update_data_product(
        product.id,
        changes(product, definition="Revised purpose"),
        world.db,
        world.requester,
    )
    assert saved.status == "published" and saved.current_published_version == "1.0.1"
    second = publication_service.read_release(
        product.id, "1.0.1", world.db, world.requester
    )
    assert second.predecessor_release_id == first.id
    description = second.declaration["description"]
    assert isinstance(description, dict) and description["purpose"] == "Revised purpose"
    assert (
        detail_service.release_yaml(
            product.id, first.version, world.db, world.requester
        ).yaml_text
        == first_yaml
    )
    assert (
        publication_service.read_release(
            product.id, first.version, world.db, world.requester
        ).schema_snapshot
        == first_snapshot
    )


@pytest.mark.parametrize(
    "failure", ["generation", "validation", "membership", "persistence", "version"]
)
@pytest.mark.parametrize("already_published", [False, True])
def test_complete_publication_rolls_back_and_retains_previous_release(
    world, monkeypatch, failure, already_published
):
    product, _table, _column, doc = catalog(world)
    if already_published:
        publish(world, product, doc)
    world.db.commit()
    before = (
        product.name,
        product.definition,
        product.status,
        product.current_published_version,
        product.icon,
    )
    count = world.db.scalar(select(func.count()).select_from(DataProductRelease))

    def reject(*args, **kwargs):
        if failure == "persistence":
            raise IntegrityError("test", {}, Exception("test persistence failure"))
        raise HTTPException(422, "Publication rejected for test")

    collaborator = {
        "generation": "ui_declaration",
        "validation": "compare_metadata_release"
        if already_published
        else "validate_schema_evidence",
        "membership": "stage_memberships",
        "persistence": "stage_memberships",
    }.get(failure)
    if collaborator:
        monkeypatch.setattr(publication_service, collaborator, reject)
    request = changes(
        product,
        status="published",
        definition="Must roll back",
        icon="chart",
        **({"publication_version": "1.0.9"} if failure == "version" else {}),
    )
    with pytest.raises(HTTPException):
        service.update_data_product(product.id, request, world.db, world.requester)
    world.db.refresh(product)
    assert (
        product.name,
        product.definition,
        product.status,
        product.current_published_version,
        product.icon,
    ) == before
    assert (
        world.db.scalar(select(func.count()).select_from(DataProductRelease)) == count
    )


def test_initial_creation_failure_removes_product_and_claims(world, monkeypatch):
    product, table, column, _doc = catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.commit()
    count = world.db.scalar(select(func.count()).select_from(DataProduct))

    def reject(*args, **kwargs):
        raise HTTPException(422, "Generation failed")

    monkeypatch.setattr(publication_service, "ui_declaration", reject)
    with pytest.raises(HTTPException):
        service.create_data_product(
            DataProductCreate.model_validate(
                {
                    **changes(
                        product, data_product_owner_id=world.requester.id
                    ).model_dump(
                        exclude={
                            "status",
                            "publication_version",
                            "clear_assets_for_format_change",
                        },
                        exclude_none=True,
                    ),
                    "exposed_asset_ids": [table.id],
                }
            ),
            world.db,
            world.requester,
        )
    assert world.db.scalar(select(func.count()).select_from(DataProduct)) == count
    world.db.refresh(table)
    assert table.product_family_id is None


@pytest.mark.parametrize("denial", ["authority", "owner_approval", "disabled_owner"])
def test_ordinary_save_does_not_bypass_publication_authority_or_owner(world, denial):
    product, _table, _column, _doc = catalog(world)
    if denial == "authority":
        world.requester.role = "guest"
    elif denial == "owner_approval":
        product.ownership_acknowledged = False
    else:
        world.owner.is_disabled = True
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        service.update_data_product(
            product.id, changes(product, status="published"), world.db, world.requester
        )
    assert error.value.status_code == (403 if denial == "authority" else 422)
    assert product.current_published_version is None


def test_database_guards_reject_direct_publication_downgrade_and_membership_mutation(
    world,
):
    product, table, _column, doc = catalog(world)
    with (
        pytest.raises(DBAPIError, match="PUBLICATION_REQUIRED"),
        world.db.begin_nested(),
    ):
        world.db.execute(
            update(DataProduct)
            .where(DataProduct.id == product.id)
            .values(status="published")
        )
    publish(world, product, doc)
    with (
        pytest.raises(DBAPIError, match="PRODUCT_STATUS_TRANSITION"),
        world.db.begin_nested(),
    ):
        world.db.execute(
            update(DataProduct)
            .where(DataProduct.id == product.id)
            .values(status="build")
        )
    with (
        pytest.raises(DBAPIError, match="published_product_asset_removal_forbidden"),
        world.db.begin_nested(),
    ):
        world.db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id,
                DataProductAsset.asset_id == table.id,
            )
        )
    assert product.current_published_version == "1.0.0"


def test_migration_guards_exist_without_changing_model_columns(world):
    names = set(
        world.db.scalars(
            text(
                "SELECT regexp_replace(t.tgname, '^guard_[0-9]+_', '') "
                "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname=current_schema() AND NOT t.tgisinternal "
                "AND t.tgname LIKE 'guard_%product_publication_%'"
            )
        )
    )
    assert names == {
        "product_publication_insert",
        "product_publication_update",
        "product_publication_asset_insert",
        "product_publication_asset_delete",
    }
