"""Verify deferred application publication through real credentials, UI acknowledgement and MySQL migrations."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, inspect, select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.data_products import service
from app.data_products.model import (
    ApplicationProductCreation,
    DataProduct,
    DataProductAsset,
    DataProductOwnershipTask,
    DataProductRelease,
)
from app.data_products.odps_validation import parse_declaration
from app.data_products.review_model import DataProductReview
from app.external_agents.model import ExternalAgentToken
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.data_products.test_programmatic_publication_rules_mysql import (
    application_table as application_table,
)
from tests.external_applications.test_external_applications_mysql import login
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)


@pytest.fixture
def independent_declaration(world, application_table):
    # Release the unpublished fixture's table before creating an independent family with the same display label.
    original, table, document, token = application_table
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == original.id)
    )
    world.db.commit()
    document = deepcopy(document)
    document.pop("id")
    return original, table, document, token


def test_application_accepts_okf_declaration_via_human_ownership(
    world, transport, independent_declaration
):
    # Application credentials submit the declaration, while only its nominated human approves the release.
    _original, table, document, token = independent_declaration
    source = table.source_system
    assert source is not None
    source.source_type = "unity_catalog"
    types = dict(world.db.execute(select(AssetType.code, AssetType.id)).all())
    contains = world.db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    locator = f"unity_catalog://{source.code}/cat/schema/:volume:knowledge"
    bundle = Asset(
        name="knowledge",
        source_system_id=source.id,
        external_qualified_name=locator,
        asset_type_id=types["volume"],
        status="active",
    )
    world.db.add(bundle)
    world.db.flush()
    for name in ("index.md", "okf-validation.json"):
        marker = Asset(
            name=name,
            source_system_id=source.id,
            external_qualified_name=f"{locator}/{name}",
            asset_type_id=types["file"],
            status="active",
        )
        world.db.add(marker)
        world.db.flush()
        world.db.add(
            AssetRelationship(
                source_asset_id=bundle.id,
                target_asset_id=marker.id,
                relationship_type_id=contains,
            )
        )
    world.db.commit()
    document["customProperties"][0]["value"]["data_format"] = "unstructured"
    element = {
        "kind": "volume",
        "qualified_name": locator,
        "format": "okf",
        "entry_point": "index.md",
        "validation_evidence": "okf-validation.json",
    }
    document["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [element]
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "okf-ownership"}
    created = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": document, "confirmed": True},
    )
    assert created.status_code == 202, created.text
    draft = created.json()["data_product"]
    assert draft["status"] == "build" and draft["current_release"] is None
    assert world.db.get_one(DataProduct, draft["id"]).data_format == "unstructured"

    login(transport, world.owner)
    accepted = transport.post(
        f"/data-products/{draft['id']}/acknowledge-ownership",
        json={"motivation": "I accept responsibility for this knowledge bundle."},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "published"
    assert accepted.json()["compatibility_status"] == "not_assessed"
    response = transport.get(
        f"/application/data-products/{draft['id']}", headers=headers
    )
    assert response.status_code == 200, response.text
    yaml = parse_declaration(response.json()["current_release"]["declaration_yaml"])
    assert yaml["customProperties"] == document["customProperties"]
    assert yaml["outputPorts"] == document["outputPorts"]


def test_ui_acceptance_publishes_each_major_and_increments_need_no_reacceptance(
    world, transport, independent_declaration
):
    # Only the human UI endpoint accepts accountability; discovery then observes the committed release and stored YAML.
    original, table, document, token = independent_declaration
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "independent-major",
    }
    request = {"declaration": document, "confirmed": True}
    created = transport.post(
        "/application/data-products", headers=headers, json=request
    )
    assert created.status_code == 202, created.text
    first = created.json()["data_product"]
    first_id = first["id"]
    assert first_id != original.id and first["name"] == original.name
    assert first["family_public_id"] != original.family_public_id
    assert first["status"] == "build" and not first["ownership_acknowledged"]
    assert first["current_release"] is None
    assert [asset["id"] for asset in first["assets"]] == [table.id]
    replay = transport.post("/application/data-products", headers=headers, json=request)
    assert replay.status_code == 202 and replay.json()["data_product"]["id"] == first_id
    assert (
        transport.get("/application/data-products", headers=headers).json()["items"]
        == []
    )
    assert (
        world.db.scalar(select(ApplicationProductCreation.data_product_id)) == first_id
    )
    assert (
        transport.put(
            f"/application/data-products/{first_id}", headers=headers, json=request
        ).status_code
        == 202
    )
    # A different human cannot acknowledge, and the application cannot impersonate the owner.
    assert transport.post(
        f"/data-products/{first_id}/acknowledge-ownership",
        headers=headers,
        json={"motivation": "Automatic approval"},
    ).status_code in {401, 403}
    login(transport, world.requester)
    assert (
        transport.post(
            f"/data-products/{first_id}/acknowledge-ownership",
            json={"motivation": "Not the assigned owner"},
        ).status_code
        == 403
    )
    login(transport, world.owner)
    accepted = transport.post(
        f"/data-products/{first_id}/acknowledge-ownership",
        json={"motivation": "I accept responsibility for major one"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "published"
    published = transport.get(
        f"/application/data-products/{first_id}", headers=headers
    ).json()
    assert (
        published["ownership_acknowledged"]
        and published["current_published_version"] == "1.0.0"
    )
    assert published["current_release"]["version"] == "1.0.0"
    assert first["family_public_id"] in published["current_release"]["declaration_yaml"]
    release = world.db.get(DataProductRelease, published["current_release"]["id"])
    assert (
        release is not None and release.declaration["id"] == first["family_public_id"]
    )
    assert (
        release.actor_application_id is not None
        and release.original_submitted_yaml is None
    )
    assert world.db.get(DataProduct, first_id).publication_proposal is None
    assert (
        "assets"
        not in transport.get("/application/data-products", headers=headers).json()[
            "items"
        ][0]
    )
    assert (
        transport.post(
            "/application/data-products", headers=headers, json=request
        ).status_code
        == 200
    )
    # The application and signed-in details expose only the completed score for this revision.
    assert published["review_score"] is None
    scored = world.db.scalars(
        select(DataProductReview).where(
            DataProductReview.data_product_id == first_id,
            DataProductReview.published_version == "1.0.0",
        )
    ).one()
    scored.status = "completed"
    scored.completed_at = scored.created_at
    scored.average_score = Decimal("7.8")
    world.db.commit()
    assert (
        transport.get(f"/application/data-products/{first_id}", headers=headers).json()[
            "review_score"
        ]
        == 7.8
    )
    assert transport.get(f"/data-products/{first_id}").json()["review_score"] == 7.8
    assert (
        "review_score"
        not in transport.get("/application/data-products", headers=headers).json()[
            "items"
        ][0]
    )
    # Patch and minor publication reuse the completed acknowledgement.
    for version, expected in [("1.0.1", "1.0.0"), ("1.1.0", "1.0.1")]:
        increment = deepcopy(document)
        increment["version"] = version
        increment["name"] = f"Updated label {version}"
        updated = transport.put(
            f"/application/data-products/{first_id}",
            headers=headers,
            json={
                "declaration": increment,
                "confirmed": True,
                "expected_current_version": expected,
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data_product"]["id"] == first_id
        assert (
            transport.get(
                f"/application/data-products/{first_id}", headers=headers
            ).json()["review_score"]
            is None
        )
    # A new major is a new pending entry, not implicit consent inherited from major one.
    major = deepcopy(document)
    major["version"] = "2.0.0"
    major_request = {
        "declaration": major,
        "confirmed": True,
        "expected_current_version": "1.1.0",
    }
    staged = transport.put(
        f"/application/data-products/{first_id}", headers=headers, json=major_request
    )
    assert staged.status_code == 202, staged.text
    second = staged.json()["data_product"]
    assert second["id"] != first_id and second["predecessor_id"] == first_id
    assert second["family_public_id"] == first["family_public_id"]
    assert not second["ownership_acknowledged"] and second["current_release"] is None
    retry = transport.put(
        f"/application/data-products/{first_id}", headers=headers, json=major_request
    )
    assert (
        retry.status_code == 202 and retry.json()["data_product"]["id"] == second["id"]
    )
    accepted_major = transport.post(
        f"/data-products/{second['id']}/acknowledge-ownership",
        json={"motivation": "I accept responsibility for major two"},
    )
    assert accepted_major.status_code == 200, accepted_major.text
    assert accepted_major.json()["status"] == "published"
    items = transport.get("/application/data-products", headers=headers).json()["items"]
    assert {item["id"] for item in items} == {first_id, second["id"]}
    tasks = list(
        world.db.scalars(
            select(DataProductOwnershipTask).where(
                DataProductOwnershipTask.data_product_id.in_([first_id, second["id"]])
            )
        )
    )
    assert len(tasks) == 2 and all(task.status == "completed" for task in tasks)
    receipt = transport.put(
        f"/application/data-products/{first_id}", headers=headers, json=major_request
    )
    assert (
        receipt.status_code == 200
        and receipt.json()["data_product"]["id"] == second["id"]
    )
    assert inspect(world.db.connection()).has_table("application_product_creation")


def test_creation_key_conflict_and_deleted_draft_tombstone(
    world, transport, independent_declaration
):
    # A committed consumed key cannot be reused for another declaration or to resurrect a deleted pending Product.
    _original, _table, document, token = independent_declaration
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "consumed"}
    request = {"declaration": document, "confirmed": True}
    response = transport.post(
        "/application/data-products", headers=headers, json=request
    )
    assert response.status_code == 202, response.text
    changed = deepcopy(document)
    changed["name"] = "Different creation"
    conflict = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": changed, "confirmed": True},
    )
    assert (
        conflict.status_code == 409
        and conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    )
    service.delete_data_product(
        response.json()["data_product"]["id"], world.db, world.requester
    )
    replay = transport.post("/application/data-products", headers=headers, json=request)
    assert replay.status_code == 410, replay.text
    assert replay.json()["detail"]["code"] == "CREATED_PRODUCT_DELETED"


def test_failed_ui_publication_keeps_acknowledgement_and_task_pending(
    world, transport, independent_declaration
):
    # Catalog drift is an explicit validation error and cannot leave a completed task without a valid release.
    _original, table, document, token = independent_declaration
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "drift"}
    response = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": document, "confirmed": True},
    )
    assert response.status_code == 202, response.text
    product_id = response.json()["data_product"]["id"]
    table.source_system.is_active = False
    world.db.commit()
    login(transport, world.owner)
    accepted = transport.post(
        f"/data-products/{product_id}/acknowledge-ownership",
        json={"motivation": "I accept responsibility"},
    )
    assert accepted.status_code in {409, 422}, accepted.text
    world.db.expire_all()
    product = world.db.get(DataProduct, product_id)
    assert product is not None and not product.ownership_acknowledged
    assert product.current_published_version is None
    task = world.db.scalar(
        select(DataProductOwnershipTask).where(
            DataProductOwnershipTask.data_product_id == product_id
        )
    )
    assert task is not None and task.status == "pending"


@pytest.mark.parametrize("change", ["revoked", "expired"])
def test_originating_token_loss_leaves_owner_task_pending(
    world, transport, independent_declaration, change
):
    # A real human acknowledgement rolls back when the staged request's original token loses authority.
    _, _, document, token = independent_declaration
    response = transport.post(
        "/application/data-products",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "token-check"},
        json={"declaration": document, "confirmed": True},
    )
    assert response.status_code == 202, response.text
    product_id = response.json()["data_product"]["id"]
    product = world.db.get_one(DataProduct, product_id)
    proposal = product.publication_proposal
    assert proposal is not None
    authority = proposal["application_publication"]
    assert isinstance(authority, dict)
    credential = world.db.get_one(ExternalAgentToken, authority["credential_id"])
    now = datetime.now(UTC).replace(tzinfo=None)
    if change == "revoked":
        credential.revoked_at = now
    else:
        credential.expires_at = now - timedelta(seconds=1)
    world.db.commit()

    login(transport, world.owner)
    accepted = transport.post(
        f"/data-products/{product_id}/acknowledge-ownership",
        json={"motivation": "I accept responsibility"},
    )
    assert accepted.status_code == 409, accepted.text
    assert accepted.json()["detail"]["code"] == "PUBLICATION_AUTHORIZATION"
    world.db.refresh(product)
    assert not product.ownership_acknowledged
    assert product.current_published_version is None
    assert (
        world.db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product_id
            )
        )
        is None
    )
    task = world.db.scalar(
        select(DataProductOwnershipTask).where(
            DataProductOwnershipTask.data_product_id == product_id
        )
    )
    assert task is not None and task.status == "pending"


def test_draft_only_application_cannot_publish_on_human_acknowledgement(
    world, transport, independent_declaration
):
    # Preparing an ownership proposal never silently grants publication to a draft-only integration.
    from app.external_agents.model import ExternalApplication

    original, _table, document, token = independent_declaration
    registration = world.db.scalars(select(ExternalApplication)).one()
    registration.permissions = [
        "data_product_get",
        "data_product_create_publication_draft",
        "data_product_publish.nominate_owner",
    ]
    world.db.commit()
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "draft-only"}
    created = transport.post(
        "/application/data-products",
        headers=headers,
        json={"declaration": document, "confirmed": True},
    )
    assert created.status_code == 202, created.text
    product_id = created.json()["data_product"]["id"]
    login(transport, world.owner)
    accepted = transport.post(
        f"/data-products/{product_id}/acknowledge-ownership",
        json={"motivation": "I accept responsibility for this draft"},
    )
    assert accepted.status_code == 200, accepted.text
    product = world.db.get_one(DataProduct, product_id)
    assert product.ownership_acknowledged and product.status == "build"
    assert product.current_published_version is None
    assert (
        world.db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product_id
            )
        )
        is None
    )
    assert (
        transport.put(
            f"/application/data-products/{product_id}",
            headers=headers,
            json={"declaration": document, "confirmed": True},
        ).status_code
        == 403
    )
