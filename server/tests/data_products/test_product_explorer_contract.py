"""The Product entry uses the same authenticated Data Explorer response contract."""

from fastapi.testclient import TestClient

from app.main import app


def test_product_explorer_requires_authentication():
    # Anonymous catalogue browsing does not grant access to the authenticated semantic graph.
    with TestClient(app) as client:
        response = client.get("/data-products/22/explorer")
    assert response.status_code == 401


def test_product_explorer_uses_shared_schema():
    # Client generation sees the new starting kind in the existing ExplorerGraph contract.
    schema = app.openapi()
    response = schema["paths"]["/data-products/{product_id}/explorer"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["schema"]
    assert response["$ref"].endswith("/ExplorerGraph")
    assert (
        "data_product"
        in schema["components"]["schemas"]["ExplorerGraph"]["properties"]["root_kind"][
            "enum"
        ]
    )


def test_column_scope_resolves_parent_within_its_output_port():
    # Identical local table names in different ports must not broaden a published column projection.
    from app.business_terms.explorer import parent_membership_allowed
    from app.data_products.model import DataProductRelease

    release = DataProductRelease(
        schema_snapshot={
            "elements": {
                "one/table": {"asset_id": 10, "kind": "table"},
                "one/allowed": {"asset_id": 11, "kind": "column", "parent": "table"},
                "two/table": {"asset_id": 20, "kind": "table"},
                "two/allowed": {"asset_id": 21, "kind": "column", "parent": "table"},
            }
        }
    )
    assert parent_membership_allowed(release, 11, 10)
    assert not parent_membership_allowed(release, 12, 10)
    assert parent_membership_allowed(release, 21, 20)
    assert not parent_membership_allowed(release, 22, 20)
