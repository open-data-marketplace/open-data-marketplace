"""Real credentials obey selective grants without inheriting their issuer's authority."""

from app.external_applications import service
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
)
from tests.external_applications.test_external_applications_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_external_applications_mysql import setup
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)
from tests.external_applications.test_external_applications_mysql import world as world


def test_application_with_no_grants_cannot_read_and_live_revocation_applies(
    world, transport
):
    # An enabled application and a valid token establish identity, never implicit API access.
    product, _asset, _doc, _publisher, _credential, _secret = setup(world)
    data = dict(
        name="Finance reader",
        description="Read selected metadata",
        domain_id=product.domain_id,
    )
    application = service.create_application(
        world.db, world.requester, ExternalApplicationConfiguration.model_validate(data)
    )
    assert application.permissions == []
    _, secret = service.issue_token(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationTokenCreate(expires_at=None),
    )
    headers = {"Authorization": f"Bearer {secret}"}
    assert transport.get("/application/assets", headers=headers).status_code == 403
    assert (
        transport.get("/application/data-products", headers=headers).status_code == 403
    )
    # A metadata reader works with the same credential, while Product authority stays denied.
    service.update_application(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationConfiguration.model_validate(
            data | {"api_permissions": ["asset_read"]}
        ),
    )
    assert transport.get("/application/assets", headers=headers).status_code == 200
    assert (
        transport.get("/application/data-products", headers=headers).status_code == 403
    )
    # Legacy clients saving registration details preserve the explicitly selected grants.
    service.update_application(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationConfiguration.model_validate(data),
    )
    assert application.permissions == ["asset_read"]
    service.update_application(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationConfiguration.model_validate(data | {"api_permissions": []}),
    )
    assert transport.get("/application/assets", headers=headers).status_code == 403


def test_product_reader_authenticates_without_publication_grants(world, transport):
    # Product discovery no longer requires the complete publication bundle at authentication.
    product, _asset, _doc, application, _credential, secret = setup(world)
    service.update_application(
        world.db,
        world.requester,
        application.id,
        ExternalApplicationConfiguration(
            name=application.name,
            description=application.description,
            domain_id=product.domain_id,
            api_permissions=["data_product_get"],
        ),
    )
    headers = {"Authorization": f"Bearer {secret}"}
    assert (
        transport.get("/application/data-products", headers=headers).status_code == 200
    )
    assert (
        transport.get(
            f"/application/data-products/{product.id}", headers=headers
        ).status_code
        == 200
    )
    assert transport.get("/application/assets", headers=headers).status_code == 403


def test_catalogue_permission_updates_preserve_separate_manual_source_grants(world):
    # Editing the catalogue selection, including revoking every API grant, cannot revoke source-specific access.
    product, _asset, _doc, application, _credential, _secret = setup(world)
    application.permissions = [*application.permissions, "manual_asset_maintenance:123"]
    world.db.commit()
    for selected in (["asset_read"], []):
        service.update_application(
            world.db,
            world.requester,
            application.id,
            ExternalApplicationConfiguration(
                name=application.name,
                description=application.description,
                domain_id=product.domain_id,
                api_permissions=selected,
            ),
        )
        assert application.permissions == sorted(
            [*selected, "manual_asset_maintenance:123"]
        )
