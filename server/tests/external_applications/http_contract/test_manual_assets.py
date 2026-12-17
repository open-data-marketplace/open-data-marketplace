"""Verify per-source grants and the persisted Manual Asset lifecycle."""

from urllib.parse import quote

from sqlalchemy import select

from app.assets.history_model import AssetHistory
from app.assets.model import Asset
from app.source_systems.model import SourceSystem
from tests.external_applications.http_contract.support import status

BASE = "/manual-sources/{source_code}/assets"
OPERATIONS = {
    f"GET {BASE}",
    f"POST {BASE}",
    f"PATCH {BASE}",
    f"POST {BASE}/relocate",
    f"POST {BASE}/archive",
    f"POST {BASE}/restore",
}


def target(asset):
    # Each mutation is scoped to the current identity and version.
    return {key: asset[key] for key in ("global_asset_name", "version")}


def test_manual_asset_lifecycle(http_api, api_database, api_owner):
    # A Manual Source grant is issued separately from the global API permission catalogue.
    _, _, domain, foreign = api_owner
    with api_database.begin() as db:
        db.add_all(
            [
                SourceSystem(
                    code=f"http-manual-{item.id}",
                    name=item.name,
                    source_type="manual",
                    data_domain_id=item.id,
                )
                for item in (domain, foreign)
            ]
        )
    code = f"http-manual-{domain.id}"
    path = f"/manual-sources/{code}/assets"
    application = http_api.credentials["all"]
    grant = f"/admin/external-applications/{application.application_id}/manual-source-grants/{code}"
    status(http_api.request("GET", path, token=application.token), 403)
    status(http_api.admin.put(grant, json={"enabled": True}), 204)
    name = f"{code}::manual://{code}/{quote('Résumé', safe='')}"
    created = http_api.call(
        f"POST {BASE}",
        path=path,
        expected=201,
        json={"global_asset_name": name, "asset_type": "table"},
    ).json()
    assert created["global_asset_name"] == name and created["asset_type"] == "table"
    page = http_api.call(f"GET {BASE}", path=path).json()
    assert [row["id"] for row in page["items"]] == [created["id"]]
    edited = http_api.call(
        f"PATCH {BASE}",
        path=path,
        json={
            **target(created),
            "description": "Manual source description",
        },
    ).json()
    assert edited["description"] == "Manual source description"
    status(
        http_api.request(
            "PATCH",
            path,
            token=application.token,
            json={**target(created), "description": "Stale edit"},
        ),
        409,
    )
    new_name = f"{code}::manual://{code}/Archive"
    renamed = http_api.call(
        f"POST {BASE}/relocate",
        path=path + "/relocate",
        json={
            **target(edited),
            "new_global_asset_name": new_name,
        },
    ).json()
    assert renamed["global_asset_name"] == new_name and renamed["id"] == created["id"]
    archived = http_api.call(
        f"POST {BASE}/archive", path=path + "/archive", json=target(renamed)
    ).json()
    assert archived["status"] == "archived"
    restored = http_api.call(
        f"POST {BASE}/restore", path=path + "/restore", json=target(archived)
    ).json()
    assert restored["id"] == created["id"] and restored["status"] == "active"
    with api_database() as db:
        asset = db.get_one(Asset, created["id"])
        assert (
            asset.description == edited["description"]
            and asset.status == restored["status"]
        )
        history = db.scalars(
            select(AssetHistory).where(AssetHistory.asset_id == asset.id)
        ).all()
        assert history and {record.application_id for record in history} == {
            application.application_id
        }
    status(http_api.admin.put(grant, json={"enabled": False}), 204)
    status(http_api.request("GET", path, token=application.token), 403)
    http_api.complete(OPERATIONS)
