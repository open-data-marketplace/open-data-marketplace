"""Authentication and generated graph contracts apply equally to Logical starting subjects."""

from fastapi.testclient import TestClient

from app.main import app


def test_logical_explorer_requires_a_signed_in_reader():
    # Anonymous clients cannot obtain graph context through a newly added route.
    with TestClient(app) as client:
        response = client.get("/logical-data-models/3/explorer?entity_id=17")
    assert response.status_code == 401


def test_both_root_kinds_are_documented_in_the_shared_contract():
    # Client generation uses one ExplorerGraph for every supported starting subject.
    schema = app.openapi()
    assert schema["paths"]["/logical-data-models/{model_id}/explorer"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/ExplorerGraph")
    kinds = schema["components"]["schemas"]["ExplorerGraph"]["properties"]["root_kind"][
        "enum"
    ]
    assert set(kinds) == {
        "business_object",
        "business_attribute",
        "logical_entity",
        "logical_attribute",
        "data_product",
        "use_case",
        "asset",
    }
