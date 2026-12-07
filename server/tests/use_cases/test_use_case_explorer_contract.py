"""Use Case exploration requires authentication and the shared Explorer graph contract."""

from fastapi.testclient import TestClient

from app.main import app


def test_use_case_explorer_requires_authentication():
    # Public catalogue reads do not bypass the Explorer's signed-in metadata scope.
    with TestClient(app) as client:
        response = client.get("/use-cases/13/explorer")
    assert response.status_code == 401


def test_use_case_entry_uses_the_shared_explorer_schema():
    # Generated clients receive the new starting kind without a parallel graph model.
    schema = app.openapi()
    response = schema["paths"]["/use-cases/{use_case_id}/explorer"]["get"]["responses"][
        "200"
    ]["content"]["application/json"]["schema"]
    assert response["$ref"].endswith("/ExplorerGraph")
    assert (
        "use_case"
        in schema["components"]["schemas"]["ExplorerGraph"]["properties"]["root_kind"][
            "enum"
        ]
    )
