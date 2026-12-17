"""Keep API transport declarations aligned with their actual public responses."""

import json
import re
from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.assets.lineage_import_schemas import (
    LineageDocument,
    LineageRequestValidationResponse,
)
from app.assets.schemas import (
    AssetAttributeTypeCreate,
    AssetAttributeTypeUpdate,
    AssetTypeCreate,
    AssetTypeUpdate,
)
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.http_errors import RequestValidationResponse
from app.data_issues.similarity import SimilarIssueInput, SimilarIssuePage
from app.main import app
from app.users.model import User

CLIENT_ROOT = Path(__file__).resolve().parents[2] / "client"
PUBLIC_PATHS = {
    # Installation identity and approved raster assets are needed before sign-in.
    "/branding/public",
    "/branding/assets/{identifier}",
    # Entry configuration and absent-session bootstrap are readable in both access modes.
    "/config/public",
    "/auth/session",
    # The developer reference exposes registry schemas and access descriptions.
    "/developer/mcp-reference",
    # Markdown publication deliberately exposes a bounded anonymous read surface.
    "/llms.txt",
    "/markdown/index.md",
    "/markdown/{category}/index.md",
    "/markdown/{category}/{identity}.md",
    "/markdown/{category}/{identity}/relationships/{key}.md",
    "/auth/register",
    "/auth/login",
    "/auth/logout",
    "/auth/providers",
    "/auth/oidc/login",
    "/auth/oidc/callback",
}

# Issue similarity is exposed through MCP, so its browser types use the same
# authoritative Pydantic documents as generate-issue-similarity-types.mjs.
MCP_SCHEMAS = {}
for model in (SimilarIssueInput, SimilarIssuePage):
    document = model.model_json_schema(ref_template="#/components/schemas/{model}")
    MCP_SCHEMAS.update(document.pop("$defs", {}))
    MCP_SCHEMAS[model.__name__] = document


def generated_contracts() -> list[tuple[Path, str]]:
    # Existing generation commands record schema aliases used by browser services.
    scripts = json.loads((CLIENT_ROOT / "package.json").read_text())["scripts"]
    aliases = {
        "domain": "DomainResponse",
        "data_product_asset_page": "DataProductAssetPageResponse",
        "available_data_product_asset_page": "AvailableDataProductAssetPageResponse",
        "marketplace_activity_feed": "MarketplaceActivityFeedResponse",
        "marketplace_recent_activity": "MarketplaceRecentActivityResponse",
    }
    for script in scripts.values():
        for schema, _export, filename in re.findall(
            r"generate-domain-type.mjs (\w+) (\w+) (\w+)", script
        ):
            aliases[filename] = schema
    contracts = []
    for path in sorted((CLIENT_ROOT / "src/services/generated").glob("*.ts")):
        source = path.read_text()
        # Starter relationship values come from catalogue seed data, not an API schema.
        if source.startswith(
            "// Generated from server/app/relationships/type_service.py"
        ):
            continue
        # A response can re-export the same projection under its OpenAPI name.
        alias = re.fullmatch(
            r"export type \{ (\w+) as (\w+) \} from '\./(\w+)'\s*", source
        )
        if alias:
            target = path.with_name(f"{alias[3]}.ts")
            assert re.search(
                rf"export (?:interface|type) {alias[1]}\b", target.read_text()
            )
            contracts.append((target, alias[2]))
            continue
        declaration = re.search(r"export (?:interface|type) (\w+)", source)
        assert declaration is not None, path
        # Pydantic's recursive input/output schemas need their original hyphenated OpenAPI identities.
        provenance = re.search(r"^// OpenAPI schema: ([\w-]+)$", source, re.MULTILINE)
        contracts.append(
            (
                path,
                provenance[1] if provenance else aliases.get(path.stem, declaration[1]),
            )
        )
    return contracts


@pytest.mark.parametrize(
    ("path", "schema_name"), generated_contracts(), ids=lambda value: str(value)
)
def test_generated_contract_fields_follow_server_schemas(
    path: Path, schema_name: str
) -> None:
    # Inherited response fields and request defaults must reach every checked-in browser projection.
    document = app.openapi()
    query = re.search(r"^// OpenAPI query: (/\S+)$", path.read_text(), re.MULTILINE)
    if query:
        # FastAPI query models are expanded parameters; verify their checked-in projection directly.
        parameters = [
            parameter
            for parameter in document["paths"][query[1]]["get"]["parameters"]
            if parameter["in"] == "query"
        ]
        schema = {
            "properties": {
                parameter["name"]: parameter["schema"] for parameter in parameters
            },
            "required": [
                parameter["name"]
                for parameter in parameters
                if parameter.get("required")
            ],
        }
    else:
        schemas = document["components"]["schemas"]
        schema = (
            schemas[schema_name] if schema_name in schemas else MCP_SCHEMAS[schema_name]
        )
    if "properties" not in schema:
        return
    fields = {
        name: not optional
        for name, optional in re.findall(
            r"^  (\w+)(\?)?:", path.read_text(), re.MULTILINE
        )
    }
    assert fields == {
        name: name in schema.get("required", []) for name in schema["properties"]
    }, f"Regenerate {path.name} from {schema_name}"


@pytest.mark.parametrize(
    ("path", "method"),
    [
        (path, method)
        for path, operations in app.openapi()["paths"].items()
        if path not in PUBLIC_PATHS
        for method in operations
    ],
)
def test_every_catalogue_operation_requires_authentication(
    path: str, method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Private deployments reject catalogue reads and writes before touching data, including public-safe projections.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides.pop(get_current_user, None)
    try:
        response = TestClient(app).request(method, re.sub(r"\{[^}]+\}", "1", path))
        assert response.status_code == 401, response.text
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    # Transport checks must never query or change the application's database.
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("failure", ["password", "confirmation", "extra"])
def test_account_validation_never_reflects_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, prefix: str, failure: str
) -> None:
    # Both field and whole-account failures must keep credentials out of HTTP diagnostics.
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    secret = "Audit-Password9!"
    payload: dict[str, object] = {
        "username": "review",
        "firstname": "Review",
        "lastname": "Test",
        "email": "review@example.test",
        "password": secret,
        "password_confirmation": secret,
    }
    if failure == "password":
        secret = "weak-secret"
        payload["password"] = secret
    elif failure == "confirmation":
        payload["password_confirmation"] = "confirmation-secret"
    else:
        payload["unexpected"] = {"password": secret}
    response = client.post(f"{prefix}/auth/register", json=payload)
    assert response.status_code == 422
    assert secret not in response.text
    assert "confirmation-secret" not in response.text
    parsed = RequestValidationResponse.model_validate(response.json())
    assert parsed.detail
    assert all(
        set(issue) == {"loc", "msg", "type"} for issue in response.json()["detail"]
    )


@pytest.mark.parametrize("path,status", [("login", "302"), ("callback", "303")])
def test_oidc_openapi_documents_redirects(path: str, status: str) -> None:
    # Browser sign-in navigates through redirects and never returns a JSON success body.
    responses = app.openapi()["paths"][f"/auth/oidc/{path}"]["get"]["responses"]
    assert status in responses
    assert "200" not in responses
    assert "content" not in responses[status]


def test_lineage_template_matches_its_document_contract(client: TestClient) -> None:
    # The downloadable example must remain a valid document for the import workflow.
    response = client.get("/lineage/import/template")
    assert response.status_code == 200
    LineageDocument.model_validate(response.json())
    schema = app.openapi()["paths"]["/lineage/import/template"]["get"]["responses"][
        "200"
    ]
    assert schema["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/LineageDocument"
    }


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_lineage_validation_preserves_its_safe_custom_contract(
    client: TestClient, prefix: str
) -> None:
    # Custom lineage errors keep their actionable paths instead of ordinary FastAPI locations.
    response = client.post(f"{prefix}/lineage/import", json={"content": 12})
    assert response.status_code == 422
    parsed = LineageRequestValidationResponse.model_validate(response.json())
    assert parsed.detail[0].path == "body.content"
    schema = app.openapi()["paths"]["/lineage/import"]["post"]["responses"]["422"]
    assert schema["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/LineageRequestValidationResponse"
    }


def test_taxonomy_openapi_includes_import_failures() -> None:
    # Invalid uploads and import conflicts return an import report; malformed requests use validation issues.
    responses = app.openapi()["paths"]["/glossaries/{glossary_id}/taxonomy-import"][
        "post"
    ]["responses"]
    assert responses["409"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/TaxonomyImportResult"
    }
    alternatives = responses["422"]["content"]["application/json"]["schema"]["anyOf"]
    assert {item["$ref"] for item in alternatives} == {
        "#/components/schemas/TaxonomyImportResult",
        "#/components/schemas/RequestValidationResponse",
    }


@pytest.mark.parametrize("sort_order", [-(2**31) - 1, 2**31])
@pytest.mark.parametrize(
    ("method", "path", "fields"),
    [
        ("POST", "/asset-types", {"code": "table", "name": "Table"}),
        ("PATCH", "/asset-types/1", {}),
        (
            "POST",
            "/asset-types/1/attribute-types",
            {"code": "label", "name": "Label", "data_type": "string"},
        ),
        ("PATCH", "/asset-attribute-types/1", {}),
    ],
)
def test_sort_order_overflow_is_a_validation_error(
    client: TestClient,
    sort_order: int,
    method: str,
    path: str,
    fields: dict[str, str],
) -> None:
    # Values outside the stored INT range must never reach MySQL and cause an internal error.
    response = client.request(method, path, json={**fields, "sort_order": sort_order})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "sort_order"]


@pytest.mark.parametrize("sort_order", [-(2**31), 2**31 - 1])
@pytest.mark.parametrize(
    "schema",
    [
        AssetTypeCreate,
        AssetTypeUpdate,
        AssetAttributeTypeCreate,
        AssetAttributeTypeUpdate,
    ],
)
def test_sort_order_preserves_supported_storage_boundaries(
    sort_order: int,
    schema: type[
        AssetTypeCreate
        | AssetTypeUpdate
        | AssetAttributeTypeCreate
        | AssetAttributeTypeUpdate
    ],
) -> None:
    # Both valid extremes, including negative display ordering, retain their existing meaning.
    fields: dict[str, object] = {"sort_order": sort_order}
    if schema in (AssetTypeCreate, AssetAttributeTypeCreate):
        fields.update(code="label", name="Label")
    if schema is AssetAttributeTypeCreate:
        fields["data_type"] = "string"
    assert schema.model_validate(fields).sort_order == sort_order
