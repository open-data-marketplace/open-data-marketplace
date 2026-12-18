"""Application Asset edits preserve domain fences, curated ownership and atomic history."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.assets.history_model import AssetHistory
from app.assets.model import Asset
from app.assets.ownership_service import resolve_ownership
from app.assets.schemas import AssetBusinessMetadataUpdate
from app.audit.model import AuditRecord
from app.authorization.principal import ApplicationPrincipal
from app.core.http_errors import HttpErrorResponse
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_applications import asset_service, service
from tests.assets.test_application_assets_mysql import inventory as inventory
from tests.assets.test_application_assets_mysql import pytestmark as pytestmark
from tests.assets.test_application_assets_mysql import transport as transport
from tests.assets.test_application_assets_mysql import world as world
from tests.external_applications.test_external_applications_mysql import login


@pytest.fixture
def writer(world, inventory):
    # Existing read and publication grants do not silently acquire either new write permission.
    product, table, column, application, headers = inventory
    application.permissions = sorted(
        {*application.permissions, "asset_metadata_write", "asset_ownership_write"}
    )
    world.db.commit()
    return product, table, column, application, headers


def history(db, asset_id):
    # History measures committed changes, so authorized retries must not add another revision.
    return list(
        db.scalars(select(AssetHistory).where(AssetHistory.asset_id == asset_id))
    )


def test_description_set_clear_and_retries_are_application_attributed(
    world, transport, writer
):
    # The field uses the human editor's normalization and never changes identity or ownership.
    _product, table, _column, application, headers = writer
    path = f"/application/assets/{table.id}/description"
    before_name = table.name
    original_count = len(history(world.db, table.id))
    response = transport.patch(
        path, headers=headers, json={"description": "  Business meaning  "}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["description"] == "Business meaning"
    assert response.json()["data_owner_id"] is None
    assert table.name == before_name
    rows = history(world.db, table.id)
    assert len(rows) == original_count + 1
    event = rows[-1]
    assert event.actor_kind == "application" and event.application_id == application.id
    assert (
        event.user_id is None
        and event.agent_id is None
        and event.change_source == "api"
    )
    audit = world.db.scalar(
        select(AuditRecord).where(
            AuditRecord.actor_kind == "application",
            AuditRecord.actor_id == str(application.id),
            AuditRecord.subject_id == str(table.id),
            AuditRecord.operation == "update",
        )
    )
    assert audit is not None
    repeated = transport.patch(
        path, headers=headers, json={"description": "Business meaning"}
    )
    assert repeated.status_code == 200
    assert len(history(world.db, table.id)) == len(rows)
    assert repeated.json()["updated_at"] == response.json()["updated_at"]
    cleared = transport.patch(path, headers=headers, json={"description": None})
    assert cleared.status_code == 200 and cleared.json()["description"] is None
    assert (
        transport.get(f"/application/assets/{table.id}", headers=headers).json()[
            "description"
        ]
        is None
    )


def test_ownership_assign_replace_clear_and_inheritance(world, transport, writer):
    # Assigning a parent never copies ownership to descendants; clearing a child restores inheritance.
    _product, table, column, _application, headers = writer
    path = f"/application/assets/{table.id}/ownership"
    assigned = transport.patch(
        path, headers=headers, json={"data_owner_id": world.owner.id}
    )
    assert assigned.status_code == 200, assigned.text
    since = assigned.json()["data_owner_since"]
    assert since and assigned.json()["data_owner_id"] == world.owner.id
    repeated = transport.patch(
        path, headers=headers, json={"data_owner_id": world.owner.id}
    )
    assert repeated.json()["data_owner_since"] == since
    assert column.data_owner_id is None
    inherited = resolve_ownership(column, world.db)
    assert (
        inherited.effective is not None
        and inherited.effective.owner.id == world.owner.id
    )
    child_path = f"/application/assets/{column.id}/ownership"
    child = transport.patch(
        child_path, headers=headers, json={"data_owner_id": world.requester.id}
    )
    assert child.status_code == 200
    replacement = transport.patch(
        path, headers=headers, json={"data_owner_id": world.requester.id}
    )
    assert replacement.status_code == 200
    assert replacement.json()["data_owner_since"] != since
    cleared = transport.patch(child_path, headers=headers, json={"data_owner_id": None})
    assert cleared.status_code == 200 and cleared.json()["data_owner_since"] is None
    restored = resolve_ownership(column, world.db)
    assert (
        restored.effective is not None
        and restored.effective.owner.id == world.requester.id
    )
    detail = transport.get(f"/application/assets/{table.id}", headers=headers).json()
    assert detail["data_owner_id"] == world.requester.id
    assert detail["data_owner_since"] == replacement.json()["data_owner_since"]
    assert "email" not in replacement.text and "username" not in replacement.text


@pytest.mark.parametrize(
    "endpoint,body",
    [
        ("description", {"description": "change"}),
        ("ownership", {"data_owner_id": None}),
    ],
)
def test_each_write_requires_current_grant_and_explicit_bearer(
    world, transport, inventory, endpoint, body
):
    # A publisher, reader or administrator cookie is not application write authority, even for a no-op clear.
    _product, table, _column, application, headers = inventory
    login(transport, world.requester)
    path = f"/application/assets/{table.id}/{endpoint}"
    assert transport.patch(path, json=body).status_code == 401
    assert transport.patch(path, headers=headers, json=body).status_code == 403
    permission = (
        "asset_metadata_write" if endpoint == "description" else "asset_ownership_write"
    )
    other = (
        "asset_ownership_write" if endpoint == "description" else "asset_metadata_write"
    )
    application.permissions = sorted({*application.permissions, other})
    world.db.commit()
    assert transport.patch(path, headers=headers, json=body).status_code == 403
    application.permissions = sorted({*application.permissions, permission})
    world.db.commit()
    assert transport.patch(path, headers=headers, json=body).status_code == 200
    application.permissions = [
        grant for grant in application.permissions if grant != permission
    ]
    world.db.commit()
    assert transport.patch(path, headers=headers, json=body).status_code == 403


def test_unknown_owner_rolls_back_combined_service_update(world, transport, writer):
    # Reusable services validate both fields together before changing any catalogue state.
    product, table, _column, application, headers = writer
    token_id = service.authenticate_application(
        world.db, headers["Authorization"]
    ).credential_id
    actor = ApplicationPrincipal(
        application.id,
        token_id,
        application.name,
        product.domain_id,
        frozenset(application.permissions),
    )
    original = table.description
    with pytest.raises(HTTPException) as error:
        asset_service.update_business_metadata(
            table.id,
            AssetBusinessMetadataUpdate(
                description="must roll back", data_owner_id=2**31 - 1
            ),
            world.db,
            actor,
        )
    assert error.value.status_code == 404
    assert world.db.get_one(Asset, table.id).description == original


def test_foreign_excluded_missing_and_domain_reassignment_stay_hidden(
    world, transport, writer
):
    # Effective per-Asset scope is authoritative even when the Source defaults to the application's domain.
    product, table, column, application, headers = writer
    foreign = Domain(
        name=uuid4().hex, description="Foreign", functional_owner_id=world.requester.id
    )
    world.db.add(foreign)
    world.db.flush()
    stale = service.authenticate_application(world.db, headers["Authorization"])
    table.data_domain_id = foreign.id
    column.scan_eligible = False
    world.db.commit()
    for identifier in [table.id, column.id, 2**31 - 1]:
        # Both field updates and detail reads expose the documented message-only error.
        path = f"/application/assets/{identifier}"
        for result in (
            transport.get(path, headers=headers),
            transport.patch(
                f"{path}/description", headers=headers, json={"description": "hidden"}
            ),
            transport.patch(
                f"{path}/ownership", headers=headers, json={"data_owner_id": None}
            ),
        ):
            assert result.status_code == 404
            assert HttpErrorResponse.model_validate(result.json()).detail
    table.data_domain_id = product.domain_id
    application.domain_id = foreign.id
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        asset_service.update_business_metadata(
            table.id, AssetBusinessMetadataUpdate(description="stale"), world.db, stale
        )
    assert error.value.status_code == 401
    assert (
        transport.patch(
            f"/application/assets/{table.id}/ownership",
            headers=headers,
            json={"data_owner_id": world.owner.id},
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "endpoint,body",
    [
        ("description", {}),
        ("description", {"description": "x" * 1001}),
        ("description", {"description": "ok", "data_owner_id": 1}),
        ("description", {"description": "ok", "status": "archived"}),
        ("ownership", {}),
        ("ownership", {"data_owner_id": 0}),
        ("ownership", {"data_owner_id": 1, "description": "not allowed"}),
        ("ownership", {"data_owner_id": None, "domain_id": 1}),
    ],
)
def test_field_contracts_reject_empty_invalid_and_unrelated_writes(
    transport, writer, endpoint, body
):
    # Narrow contracts cannot alter technical metadata or bypass the independent field permission.
    _product, table, _column, _application, headers = writer
    result = transport.patch(
        f"/application/assets/{table.id}/{endpoint}", headers=headers, json=body
    )
    assert result.status_code == 422, result.text


def test_history_failure_rolls_back_the_asset(world, transport, writer, monkeypatch):
    # An unrecordable change must never commit a new value without its history.
    _product, table, _column, _application, headers = writer
    before = table.description
    before_count = len(history(world.db, table.id))

    def fail(_db):
        # Simulate a database rejection at the shared history boundary.
        raise IntegrityError("history failed", None, Exception("test"))

    monkeypatch.setattr(asset_service, "finalize_history_unit", fail)
    result = transport.patch(
        f"/application/assets/{table.id}/description",
        headers=headers,
        json={"description": "must not survive"},
    )
    assert result.status_code == 409
    assert (
        HttpErrorResponse.model_validate(result.json()).detail
        == "Asset could not be saved"
    )
    assert world.db.get_one(Asset, table.id).description == before
    assert len(history(world.db, table.id)) == before_count


@pytest.mark.parametrize(
    "endpoint,body",
    [
        ("description", {"description": "Paused"}),
        ("ownership", {"data_owner_id": None}),
    ],
)
def test_application_asset_writes_obey_domain_contribution_pause(
    world, transport, writer, endpoint, body
):
    # Explicit Asset write grants retain the same domain pause boundary as the human editor.
    product, table, _column, _application, headers = writer
    world.db.add(
        DomainFeatureScope(
            domain_id=product.domain_id, catalogue_foundation_enabled=False
        )
    )
    world.db.commit()
    result = transport.patch(
        f"/application/assets/{table.id}/{endpoint}", headers=headers, json=body
    )
    assert result.status_code == 403, result.text
    assert result.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    assert (
        transport.get(f"/application/assets/{table.id}", headers=headers).status_code
        == 200
    )
