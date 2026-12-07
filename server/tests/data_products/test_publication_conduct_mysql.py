"""Published ownership and stored artifacts advance together through the shared service."""

from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.data_products import detail_service, publication_service, service
from app.data_products.model import DataProductRelease
from app.data_products.publication_schemas import PublishRequest
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
)
from app.users.model import User
from tests.data_products.test_product_publications_mysql import (
    programmatic_catalog as catalog,
)
from tests.data_products.test_product_publications_mysql import (
    publish_programmatic as publish,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world


@pytest.mark.parametrize("self_assignment", [False, True])
def test_published_owner_requires_acceptance_and_minor_release(world, self_assignment):
    # Even an administrator cannot approve their own nomination implicitly.
    product, _table, _column, document = catalog(world)
    original = publish(world, product, document)
    old_owner = product.data_product_owner_id
    nominee = (
        world.requester
        if self_assignment
        else User(
            username=f"nominee-{uuid4().hex}",
            password="unused",
            email="nominee@example.test",
        )
    )
    world.db.add(nominee)
    world.db.flush()
    assert nominee.id != old_owner
    before = detail_service.release_yaml(
        product.id, original.version, world.db, world.requester
    ).yaml_text
    service.update_data_product(
        product.id,
        DataProductUpdate(data_product_owner_id=nominee.id),
        world.db,
        world.requester,
    )
    assert product.data_product_owner_id == old_owner
    assert product.pending_data_product_owner_id == nominee.id
    assert not product.pending_owner_acknowledged
    assert product.current_published_version == "1.0.0"
    assert product.id in [
        task.id
        for task in service.list_ownership_tasks(world.db, nominee, 0, 100).items
    ]
    revised = deepcopy(document)
    revised["version"] = "1.1.0"
    revised["team"]["members"][0]["username"] = nominee.username
    request = PublishRequest(
        declaration=revised,
        data_product_id=product.id,
        expected_current_version="1.0.0",
        confirmed=True,
    )
    preview = publication_service.validate_publication(
        request, world.db, world.requester
    )
    assert not preview.ready_to_publish
    assert any(issue.code == "OWNER_ACKNOWLEDGEMENT" for issue in preview.warnings)
    with pytest.raises(HTTPException) as rejected:
        publication_service.publish(request, world.db, world.requester, channel="api")
    assert rejected.value.status_code == 409
    assert (
        len(
            list(
                world.db.scalars(
                    select(DataProductRelease).where(
                        DataProductRelease.data_product_id == product.id
                    )
                )
            )
        )
        == 1
    )
    service.acknowledge_ownership(
        product.id,
        DataProductOwnershipAcknowledgement(
            motivation="I accept responsibility for this Product."
        ),
        world.db,
        nominee,
    )
    assert product.data_product_owner_id == old_owner
    assert product.pending_owner_acknowledged
    # An accepted transfer is still incompatible with a patch revision.
    patch = deepcopy(revised)
    patch["version"] = "1.0.1"
    with pytest.raises(HTTPException):
        publication_service.publish(
            request.model_copy(update={"declaration": patch}),
            world.db,
            world.requester,
            channel="api",
        )
    released = publication_service.publish(
        request, world.db, world.requester, channel="api"
    )
    assert released.version == "1.1.0"
    assert product.data_product_owner_id == nominee.id
    assert product.pending_data_product_owner_id is None
    assert product.ownership_acknowledged
    assert (
        detail_service.release_yaml(
            product.id, "1.0.0", world.db, world.requester
        ).yaml_text
        == before
    )
    assert released.declaration_yaml
    # A historical exact receipt remains replayable after a later accepted owner transfer.
    assert publish(world, product, document).id == original.id


def test_generated_yaml_is_persisted_before_viewing(world, monkeypatch):
    # Viewing a generated release cannot invoke a newer YAML renderer or current catalog evidence.
    product, _table, _column, _document = catalog(world)
    service.update_data_product(
        product.id, DataProductUpdate(status="published"), world.db, world.requester
    )
    release = world.db.scalar(
        select(DataProductRelease).where(
            DataProductRelease.data_product_id == product.id
        )
    )
    assert release is not None and release.declaration_yaml

    def refuse_render(*_args, **_kwargs):
        # Stored artifacts must survive changes to the YAML renderer used for future declarations.
        raise AssertionError("A historical declaration must not be serialized again")

    monkeypatch.setattr(detail_service.yaml, "safe_dump", refuse_render)
    viewed = detail_service.release_yaml(product.id, "1.0.0", world.db, world.requester)
    assert viewed.yaml_text == release.declaration_yaml
    assert viewed.generated and viewed.read_only
