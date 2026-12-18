"""Exercise the revised table-only contract with application tokens and PostgreSQL."""

from copy import deepcopy

import pytest
import yaml
from sqlalchemy import delete, select

from app.data_products.model import DataProductAsset, DataProductRelease
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.external_applications.test_external_applications_mysql import setup
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)


@pytest.fixture
def application_table(world):
    # Keep column evidence in the catalog while exposing only the explicitly selected table.
    product, table, document, _application, _record, token = setup(world)
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id != table.id,
        )
    )
    root = document["customProperties"][0]["value"]
    root.pop("domain_id")
    root["owner_reference_kind"] = world.owner.username
    document["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [
        {
            "logical_name": "internal/team/label",
            "kind": "table",
            "qualified_name": table.external_qualified_name,
        }
    ]
    world.db.commit()
    return product, table, document, token


def test_token_domain_inference_exact_yaml_and_idempotent_receipt(
    world, transport, application_table
):
    # Successful publication persists the original omitted-domain declaration and never claims inferred columns.
    product, table, document, token = application_table
    headers = {"Authorization": f"Bearer {token}"}
    original = yaml.safe_dump(document, sort_keys=False)
    request = {"declaration": original, "data_product_id": product.id}
    preview = transport.post(
        "/data-product-publications/validate", headers=headers, json=request
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["ready_to_publish"]
    publish = {
        **request,
        "confirmed": True,
        "expected_revision": preview.json()["expected_revision"],
    }
    response = transport.post(
        "/data-product-publications", headers=headers, json=publish
    )
    assert response.status_code == 201, response.text
    release = world.db.get(DataProductRelease, response.json()["id"])
    assert release is not None
    assert release.declaration_yaml == original
    assert release.declaration == document
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id}
    retry = transport.post("/data-product-publications", headers=headers, json=publish)
    assert retry.status_code == 201, retry.text
    assert retry.json()["id"] == response.json()["id"]


@pytest.mark.parametrize(
    "failure", ["missing", "case", "trailing-space", "column", "domain", "owner"]
)
def test_application_rejections_leave_no_release(
    world, transport, application_table, failure
):
    # Real binary matching, token governance and ownership errors fail before immutable publication.
    product, table, original, token = application_table
    document = deepcopy(original)
    element = document["outputPorts"][0]["customProperties"][0]["value"]["elements"][0]
    root = document["customProperties"][0]["value"]
    expected = "QUALIFIED_NAME"
    if failure == "missing":
        element["qualified_name"] += "/not-found"
    elif failure == "case":
        element["qualified_name"] = element["qualified_name"].upper()
    elif failure == "trailing-space":
        element["qualified_name"] += " "
    elif failure == "column":
        element["kind"] = "column"
        expected = "ASSET_TYPE_UNSUPPORTED"
    elif failure == "domain":
        assert table.source_system is not None
        # Source reassignment refreshes retained inherited Asset domains before authorization.
        update_source_system(
            table.source_system.id,
            SourceSystemUpdate(data_domain_id=None),
            world.db,
            world.requester,
        )
        expected = "QUALIFIED_NAME"
    else:
        root["owner_reference_kind"] = "nonexistent-owner"
        expected = "OWNER_REFERENCE"
    response = transport.post(
        "/data-product-publications",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "declaration": document,
            "data_product_id": product.id,
            "confirmed": True,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == expected
    assert (
        world.db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product.id
            )
        )
        is None
    )


@pytest.mark.parametrize("field", ["data_product_id", "predecessor_id", "family_id"])
def test_foreign_and_missing_publication_identities_are_indistinguishable(
    world, transport, application_table, field
):
    # A scoped token cannot distinguish another Domain's Product topology from absent identities.
    from uuid import uuid4

    from app.data_products import service
    from app.data_products.schemas import DataProductCreate
    from app.domains.model import Domain

    original_product, _, document, token = application_table
    foreign_domain = Domain(
        name=uuid4().hex,
        description="Foreign Domain",
        functional_owner_id=world.requester.id,
    )
    world.db.add(foreign_domain)
    world.db.flush()
    foreign = service.create_data_product(
        DataProductCreate(
            name=uuid4().hex,
            definition="Foreign Product",
            type="subject-oriented",
            update_frequency="daily",
            status="ideation",
            domain_id=foreign_domain.id,
            data_product_owner_id=world.requester.id,
            certification_status=False,
        ),
        world.db,
        world.requester,
    )
    identity = foreign.family_id if field == "family_id" else foreign.id
    responses = [
        transport.post(
            "/data-product-publications/validate",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "declaration": document,
                **(
                    {"family_id": original_product.family_id}
                    if field == "predecessor_id"
                    else {"predecessor_id": original_product.id}
                    if field == "family_id"
                    else {}
                ),
                field: value,
            },
        )
        for value in (identity, identity + 1000000)
    ]
    assert [response.status_code for response in responses] == [404, 404]
    assert responses[0].json() == responses[1].json()


def test_steward_and_application_retries_preserve_the_same_evidence(
    world, transport, application_table
):
    # A steward reviewing an application release can replay its declaration without
    # adding the Domain that was inferred from the original application token.
    from fastapi import HTTPException

    from app.data_products import publication_service
    from app.data_products.publication_schemas import PublishRequest, ReleaseResponse

    product, _, document, token = application_table
    headers = {"Authorization": f"Bearer {token}"}
    path = "/data-product-publications"
    request = {
        "declaration": document,
        "data_product_id": product.id,
        "confirmed": True,
    }
    created = transport.post(path, headers=headers, json=request)
    assert created.status_code == 201, created.text
    identity = created.json()["id"]

    def evidence() -> ReleaseResponse:
        # Reload from storage so an in-memory receipt cannot mask a changed release.
        world.db.expire_all()
        saved = world.db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id == product.id
            )
        ).one()
        return ReleaseResponse.model_validate(saved)

    original = evidence()
    assert original.id == identity and original.actor_application_id is not None
    retry = publication_service.publish(
        PublishRequest.model_validate(request),
        world.db,
        world.requester,
        channel="steward_ui",
    )
    assert retry == original

    # Changing the declaration must conflict before any current-version check.
    document["description"]["purpose"] = "Changed historical content"
    rejected = transport.post(path, headers=headers, json=request)
    assert rejected.status_code == 409, rejected.text
    with pytest.raises(HTTPException) as conflict:
        publication_service.publish(
            PublishRequest.model_validate(request),
            world.db,
            world.requester,
            channel="steward_ui",
        )
    assert conflict.value.status_code == 409
    detail = rejected.json()["detail"]
    assert conflict.value.detail == detail
    assert detail["code"] == "VERSION_CONTENT_CONFLICT"
    assert detail["issues"][0]["path"] == "/version"
    assert detail["comparison"]["compared_release"]["id"] == identity
    assert not detail["comparison"]["permitted"]
    assert evidence() == original
