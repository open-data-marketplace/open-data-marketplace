"""Exercise Asset reads, business metadata, relationships and stitching."""

from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetType
from app.source_systems.model import SourceSystem

OPERATIONS = {
    "GET /application/assets",
    "GET /application/assets/{asset_id}",
    "PATCH /application/assets/{asset_id}/description",
    "PATCH /application/assets/{asset_id}/ownership",
    "GET /application/assets/{asset_id}/relationships",
    "GET /application/assets/{asset_id}/lineage",
    "PUT /application/lineage/edges",
    "GET /application/lineage/edges/{edge_id}",
    "DELETE /application/lineage/edges/{edge_id}",
}


def test_asset_metadata_and_lineage(http_api, api_database, api_owner):
    # Deliberately duplicate visible and foreign names so exact scope controls totals.
    owner, _, domain, foreign = api_owner
    with api_database.begin() as db:
        table_type = db.scalars(
            select(AssetType.id).where(AssetType.code == "table")
        ).one()
        systems = [
            SourceSystem(
                code=f"http-assets-{item.id}",
                name=item.name,
                source_type="mysql",
                data_domain_id=item.id,
            )
            for item in (domain, foreign)
        ]
        db.add_all(systems)
        db.flush()
        assets = [
            Asset(
                name=name,
                description="10%_résumé",
                asset_type_id=table_type,
                external_qualified_name=f"{systems[index].code}.{name}",
                source_system_id=systems[index].id,
                origin="discovered",
                status="active",
            )
            for name, index in [("Orders", 0), ("Reports", 0), ("Orders", 1)]
        ]
        db.add_all(assets)
        db.flush()
    source, target, private = assets
    asset_path = f"/application/assets/{source.id}"
    page = http_api.call(
        "GET /application/assets",
        params={"search": "10%_resume", "asset_type": "table", "limit": 1},
        caller="asset_reader",
    ).json()
    assert page["total"] == 2 and [item["id"] for item in page["items"]] == [source.id]
    detail = http_api.call(
        "GET /application/assets/{asset_id}", path=asset_path, caller="asset_reader"
    ).json()
    assert detail["name"] == source.name and detail["description"] == source.description
    assert detail["qualified_name"] == source.external_qualified_name
    assert (
        http_api.request(
            "GET",
            f"/application/assets/{private.id}",
            token=http_api.credentials["asset_reader"].token,
        ).status_code
        == 404
    )
    text = "Validated ownership metadata – €"
    assert (
        http_api.request(
            "PATCH",
            asset_path + "/description",
            token=http_api.credentials["asset_reader"].token,
            json={"description": text},
        ).status_code
        == 403
    )
    updated = http_api.call(
        "PATCH /application/assets/{asset_id}/description",
        path=asset_path + "/description",
        json={"description": text},
    ).json()
    assert updated["description"] == text
    owned = http_api.call(
        "PATCH /application/assets/{asset_id}/ownership",
        path=asset_path + "/ownership",
        json={"data_owner_id": owner.id},
    ).json()
    assert owned["data_owner_id"] == owner.id and owned["data_owner_since"]
    with api_database() as db:
        persisted = db.get_one(Asset, source.id)
        assert (persisted.description, persisted.data_owner_id) == (text, owner.id)

    body = {
        "source": {"asset_id": source.id},
        "target": {"qualified_name": target.external_qualified_name},
        "description": "File lineage",
    }
    created = http_api.call("PUT /application/lineage/edges", json=body).json()
    assert created["source"]["id"] == source.id and created["target"]["id"] == target.id
    # Equivalent selectors resolve to the same edge across every ID and name combination.
    for source_selector, target_selector in (
        ({"asset_id": source.id}, {"asset_id": target.id}),
        ({"qualified_name": source.external_qualified_name}, {"asset_id": target.id}),
        (
            {"qualified_name": source.external_qualified_name},
            {"qualified_name": target.external_qualified_name},
        ),
    ):
        response = http_api.request(
            "PUT",
            "/application/lineage/edges",
            token=http_api.credentials["all"].token,
            json={**body, "source": source_selector, "target": target_selector},
        )
        assert response.status_code == 200 and response.json()["id"] == created["id"]
    edge_path = f"/application/lineage/edges/{created['id']}"
    assert (
        http_api.call("GET /application/lineage/edges/{edge_id}", path=edge_path).json()
        == created
    )
    assert (
        http_api.request(
            "GET", edge_path, token=http_api.credentials["foreign"].token
        ).status_code
        == 404
    )
    related = http_api.call(
        "GET /application/assets/{asset_id}/relationships",
        path=asset_path + "/relationships",
    ).json()
    assert related["total"] == 1
    graph = http_api.call(
        "GET /application/assets/{asset_id}/lineage", path=asset_path + "/lineage"
    ).json()
    with api_database() as db:
        edge = db.get_one(AssetRelationship, created["id"])
        assert (edge.source_asset_id, edge.target_asset_id) == (source.id, target.id)
        assert graph["edges"][0]["id"] == edge.id
    assert (
        http_api.request(
            "PUT",
            "/application/lineage/edges",
            token=http_api.credentials["all"].token,
            json={**body, "target": {"asset_id": private.id}},
        ).status_code
        == 404
    )
    http_api.call(
        "DELETE /application/lineage/edges/{edge_id}", path=edge_path, expected=204
    )
    with api_database() as db:
        assert db.get(AssetRelationship, created["id"]) is None
    http_api.complete(OPERATIONS)
