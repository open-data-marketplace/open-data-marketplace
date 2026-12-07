"""Exercise the shared Manual Asset API with real sessions and bearer grants."""

from uuid import uuid4

from sqlalchemy import select

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.history_model import AssetHistory
from app.assets.model import AssetRelationship
from app.external_applications import service
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
)
from app.source_systems.model import SourceSystem
from tests.external_applications.test_external_applications_mysql import (
    login,
)
from tests.external_applications.test_external_applications_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)
from tests.external_applications.test_external_applications_mysql import (
    world as world,
)


def test_manual_asset_lifecycle_and_shared_authority(world, transport):
    # Each actor can change the same records, but writes require live grants and versions.
    admin = world.requester
    admin.role = "admin"
    domain_id = world.products[0].domain_id
    code = f"legacy_{uuid4().hex[:12]}"
    source = SourceSystem(
        code=code, name=code, source_type="manual", data_domain_id=domain_id
    )
    other = SourceSystem(
        code=f"{code}_other",
        name=f"{code}_other",
        source_type="manual",
        data_domain_id=domain_id,
    )
    world.db.add_all([source, other])
    world.db.commit()
    application = service.create_application(
        world.db,
        admin,
        ExternalApplicationConfiguration(
            name=code, description="Maintain technical metadata", domain_id=domain_id
        ),
    )
    _, token = service.issue_token(
        world.db, admin, application.id, ExternalApplicationTokenCreate(expires_at=None)
    )
    bearer = {"Authorization": f"Bearer {token}"}
    base = f"/manual-sources/{code}/assets"
    grant = f"/admin/external-applications/{application.id}/manual-source-grants/{code}"
    prefix = f"{code}::manual://{code}/"
    table_name = prefix + "schema/audit/Policies"
    column_name = table_name + "/Policy%2FId"
    table_data = {"global_asset_name": table_name, "asset_type": "table"}
    login(transport, admin)

    # An explicit bearer never inherits the administrator's browser rights.
    assert transport.post(base, json=table_data, headers=bearer).status_code == 403
    assert transport.put(grant, json={"enabled": True}).status_code == 204
    assert transport.get(grant).json() == {"enabled": True}
    assert (
        transport.get(
            f"/manual-sources/{other.code}/assets", headers=bearer
        ).status_code
        == 403
    )
    created = transport.post(base, json=table_data, headers=bearer)
    assert created.status_code == 201, created.text
    table = created.json()
    assert (
        transport.post(base, json={**table_data, "asset_type": "view"}).status_code
        == 409
    )
    view_name = prefix + "ActivePolicies"
    assert (
        transport.post(
            base, json={"global_asset_name": view_name, "asset_type": "view"}
        ).status_code
        == 201
    )

    # Escaped separators are identifier bytes, and containment uses the existing catalogue edge.
    column_data = {
        "global_asset_name": column_name,
        "parent_global_asset_name": table_name,
        "asset_type": "column",
        "data_type": "integer",
        "nullable": False,
        "ordinal_position": 1,
    }
    assert (
        transport.post(
            base, json={**column_data, "parent_global_asset_name": view_name}
        ).status_code
        == 422
    )
    assert (
        transport.post(base, json={**column_data, "ordinal_position": 0}).status_code
        == 422
    )
    response = transport.post(base, json=column_data)
    assert response.status_code == 201, response.text
    column = response.json()
    assert column["nullable"] is False
    # Existing catalogue routes see the persisted Column and cannot bypass Manual identity rules.
    browser = transport.get(
        f"/source-systems/{source.id}/assets", params={"asset_type_codes": "column"}
    )
    assert browser.status_code == 200, browser.text
    assert browser.json()["items"][0]["attributes"]["data_type"] == "integer"
    assert (
        transport.patch(f"/assets/{column['id']}", json={"name": "Bypass"}).status_code
        == 422
    )
    assert transport.delete(f"/assets/{table['id']}").status_code == 422
    assert (
        transport.get(base, params={"limit": 1}, headers=bearer).json()["next_after_id"]
        == table["id"]
    )
    assert (
        transport.post(
            base + "/archive", json=target(table), headers=bearer
        ).status_code
        == 409
    )

    # An application can intentionally overwrite a human edit after loading its current version.
    human_edit = transport.patch(
        base, json={**target(column), "description": "Human description"}
    )
    assert human_edit.status_code == 200, human_edit.text
    assert (
        transport.patch(
            base, json={**target(column), "description": "Stale"}, headers=bearer
        ).status_code
        == 409
    )
    app_edit = transport.patch(
        base,
        json={
            **target(human_edit.json()),
            "description": "Application description",
            "nullable": None,
        },
        headers=bearer,
    )
    assert app_edit.status_code == 200, app_edit.text
    assert (
        app_edit.json()["nullable"] is None
        and app_edit.json()["data_type"] == "integer"
    )
    assert (
        transport.patch(
            base,
            json={**target(app_edit.json()), "ordinal_position": 2},
            headers=bearer,
        ).status_code
        == 200
    )
    history = world.db.scalars(
        select(AssetHistory).where(AssetHistory.asset_id == column["id"])
    ).all()
    assert {record.actor_kind for record in history} == {"user", "application"}
    assert any(record.application_id == application.id for record in history)
    assert any(
        "/asset/metadata_json/ordinal_position" in record.changed_fields_json
        for record in history
    )

    # Renames and moves change locators and containment together while retaining the same Asset.
    new_table = prefix + "schema/audit/PoliciesNew"
    response = transport.post(
        base + "/relocate", json={**target(table), "new_global_asset_name": new_table}
    )
    assert response.status_code == 200, response.text
    table = response.json()
    new_column = new_table + "/Policy%2FId"
    assert (
        transport.get(base, params={"global_asset_name": column_name}).status_code
        == 404
    )
    child = transport.get(base, params={"global_asset_name": new_column}).json()
    assert (
        child["id"] == column["id"] and child["parent_global_asset_name"] == new_table
    )
    response = transport.post(
        base + "/relocate",
        json={
            **target(child),
            "new_global_asset_name": view_name + "/Policy%2FId",
            "parent_global_asset_name": view_name,
        },
        headers=bearer,
    )
    assert response.status_code == 200, response.text
    child = response.json()
    assert child["id"] == column["id"]
    edge = world.db.scalar(
        select(AssetRelationship).where(
            AssetRelationship.target_asset_id == child["id"]
        )
    )
    view = transport.get(base, params={"global_asset_name": view_name}).json()
    assert edge is not None and edge.source_asset_id == view["id"]

    # Archived names stay reserved and restoring a Column requires an active parent.
    archived = transport.post(base + "/archive", json=target(child)).json()
    archived_view = transport.post(base + "/archive", json=target(view)).json()
    assert archived["status"] == archived_view["status"] == "archived"
    assert (
        transport.post(
            base, json={"global_asset_name": view_name, "asset_type": "view"}
        ).status_code
        == 409
    )
    assert transport.post(base + "/restore", json=target(archived)).status_code == 409
    assert (
        transport.post(base + "/restore", json=target(archived_view)).status_code == 200
    )
    restored = transport.post(base + "/restore", json=target(archived))
    assert restored.status_code == 200 and restored.json()["id"] == child["id"]
    assert transport.put(grant, json={"enabled": False}).status_code == 204
    assert transport.get(grant).json() == {"enabled": False}
    assert transport.get(base, headers=bearer).status_code == 403


def test_custody_and_application_domain_boundaries(world, transport):
    # A custodian can write only in their Application Domain, while Application grants require a Data Domain.
    admin, custodian = world.requester, world.owner
    admin.role = "admin"
    custodian.role = "guest"
    application_domain = ApplicationDomain(
        name=uuid4().hex,
        description="Manual metadata",
        application_domain_owner_id=admin.id,
    )
    world.db.add(application_domain)
    world.db.flush()
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=custodian.id,
            application_domain_id=application_domain.id,
            role="data_custodian",
        )
    )
    code = f"legacy_{uuid4().hex[:12]}"
    source = SourceSystem(
        code=code,
        name=code,
        source_type="manual",
        application_domain_id=application_domain.id,
    )
    outside = SourceSystem(
        code=f"{code}_other", name=f"{code}_other", source_type="manual"
    )
    world.db.add_all([source, outside])
    world.db.commit()
    application = service.create_application(
        world.db,
        admin,
        ExternalApplicationConfiguration(
            name=code,
            description="Maintain technical metadata",
            domain_id=world.products[0].domain_id,
        ),
    )
    grant = f"/admin/external-applications/{application.id}/manual-source-grants/{code}"
    login(transport, admin)
    assert transport.put(grant, json={"enabled": True}).status_code == 422

    login(transport, custodian)
    assert transport.put(grant, json={"enabled": False}).status_code == 403
    for scoped_source, expected in [(source, 201), (outside, 403)]:
        result = transport.post(
            f"/manual-sources/{scoped_source.code}/assets",
            json={
                "global_asset_name": f"{scoped_source.code}::manual://{scoped_source.code}/Policies",
                "asset_type": "table",
            },
        )
        assert result.status_code == expected, result.text


def target(asset: dict) -> dict:
    # Mutation targets pair the current locator with the current version.
    return {key: asset[key] for key in ("global_asset_name", "version")}
