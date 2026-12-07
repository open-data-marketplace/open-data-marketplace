"""Asset visits expose the same authenticated Explorer graph as other starting subjects."""

from fastapi.testclient import TestClient

from app.main import app


def test_asset_explorer_requires_authentication():
    # Public Asset browsing never grants private semantic graph access.
    with TestClient(app) as client:
        response = client.get("/assets/2353/explorer")
    assert response.status_code == 401


def test_asset_explorer_uses_shared_schema():
    # Generated clients keep the Asset starting discriminator in the common graph contract.
    schema = app.openapi()
    response = schema["paths"]["/assets/{asset_id}/explorer"]["get"]["responses"]["200"]
    assert response["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ExplorerGraph"
    )
    assert (
        "asset"
        in schema["components"]["schemas"]["ExplorerGraph"]["properties"]["root_kind"][
            "enum"
        ]
    )


def test_asset_explorer_replaces_the_linkage_routes():
    with TestClient(app) as client:
        assert client.get("/assets/2353/linkage").status_code == 404
        assert client.get("/public/assets/2353/linkage").status_code == 404
    assert "AssetLinkageResponse" not in app.openapi()["components"]["schemas"]
