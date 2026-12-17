from base64 import urlsafe_b64encode
from importlib import import_module
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core import config
from app.core.database.session import SessionLocal
from app.main import app

FEATURES = (
    "branding",
    "markdown",
    "discovery",
    "users",
    "domains",
    "application_domains",
    "glossaries",
    "logical_data_models",
    "business_rules",
    "business_terms",
    "relationships",
    "data_products",
    "data_use_contracts",
    "search",
    "use_cases",
    "business_values",
    "activity",
    "taxonomy",
    "tags",
    "comments",
    "critical_data_elements",
    "classifications",
    "assets",
    "source_systems",
    "authorization",
    "semantic_index.retrieval",
    "agent",
    "external_agents",
    "external_applications",
    "semantic_index.administration",
    "audit",
    "data_quality",
    "data_issues",
)


def test_feature_routers_register_each_operation_once() -> None:
    operations = []
    operation_router = import_module("app.source_systems.operations_router").router
    # Administrator Asset moves are included through the existing Source System router.
    move_router = import_module("app.source_systems.move_router").router
    quality_module = import_module("app.data_quality.router")
    catalog_router = import_module("app.source_systems.catalog_router").router
    marketplace_catalog_router = import_module(
        "app.unity_catalog.marketplace_catalogs"
    ).router
    queue_router = import_module("app.source_systems.queue_router").router
    scan_history_router = import_module("app.source_systems.scan_history_router").router
    runtime_router = import_module("app.unity_catalog.runtime_router").router
    sql_warehouse_router = import_module(
        "app.unity_catalog.sql_warehouse.router"
    ).router
    lineage_router = import_module("app.unity_catalog.lineage.router").router
    soda_module = import_module("app.soda.router")
    # Revision endpoints are included once through their existing Data Use Contract router.
    revision_router = import_module("app.data_use_contracts.revision_router").router
    shared_routers = {
        "app.data_use_contracts.router": {
            id(revision_router): "app.data_use_contracts.revision_router",
        },
        "app.source_systems.router": {
            id(operation_router): "app.source_systems.operations_router",
            id(move_router): "app.source_systems.move_router",
            id(marketplace_catalog_router): "app.unity_catalog.marketplace_catalogs",
            id(queue_router): "app.source_systems.queue_router",
            id(scan_history_router): "app.source_systems.scan_history_router",
            id(runtime_router): "app.unity_catalog.runtime_router",
            id(sql_warehouse_router): "app.unity_catalog.sql_warehouse.router",
            id(lineage_router): "app.unity_catalog.lineage.router",
            id(soda_module.router): "app.soda.router",
        },
        "app.source_systems.scan_router": {
            id(catalog_router): "app.source_systems.catalog_router"
        },
        "app.discovery.router": {
            id(quality_module.read_router): "app.data_quality.router",
            id(quality_module.asset_router): "app.data_quality.router",
        },
        "app.data_quality.router": {
            id(quality_module.read_router): "app.data_quality.router",
            id(soda_module.evidence_router): "app.soda.router",
        },
    }
    modules = [f"app.{feature}.router" for feature in FEATURES]
    modules.append("app.source_systems.operations_router")
    # Scan policy APIs are independently registered beside connection operations.
    modules.append("app.source_systems.scan_router")
    # Application scanning has its own bearer-only API surface.
    modules.append("app.external_applications.scan_router")
    modules.append("app.external_applications.asset_router")
    modules.append("app.external_applications.quality_router")
    # Catalogue authoring and graph reads are independently mounted application API transports.
    modules.append("app.external_applications.catalog_router")
    modules.append("app.external_applications.graph_router")
    modules.append("app.external_applications.issue_router")
    # Delegation APIs are registered independently of connection administration.
    modules.append("app.source_systems.filter_group_router")
    # Optional source lineage has its own source-admin configuration router.
    modules.append("app.source_systems.lineage_router")
    modules.append("app.users.oidc_router")
    # Deployment mode bootstrap is available before any session is restored.
    modules.append("app.core.public_config")
    # Custom lineage uses a bounded transport router alongside the existing Asset routes.
    modules.append("app.assets.lineage_import_router")
    # Domain-authorized Asset moves are mounted separately from manual Asset maintenance.
    modules.append("app.assets.domain_move")
    # Manual Asset maintenance and workbook operations each own their transport.
    modules.extend(
        [
            "app.assets.definition_router",
            "app.assets.manual_router",
            "app.assets.manual_workbook_router",
        ]
    )
    # Glossary Excel review sessions use their own bounded multipart transport.
    modules.append("app.glossaries.excel.router")
    # AI mapping review is registered once alongside other Glossary operations.
    modules.append("app.glossaries.ai_mapping.router")
    modules.append("app.glossaries.collection_mapping.router")
    modules.append("app.logical_data_models.ai_mapping.router")
    # The administrator MCP log has a browser-session router separate from the mounted tool protocol.
    modules.append("app.mcp.log_router")
    # External agent identity and credential operations have their own administrative router.
    modules.append("app.external_agents.registration_router")
    # Account-owned bookmark operations are separate from catalogue CRUD.
    modules.append("app.data_products.favorites")
    modules.append("app.data_products.publication_router")
    # Live maturity metrics are served by an administrator-only feature router.
    modules.append("app.data_management_maturity.router")
    included_operations = 0
    for module in modules:
        router = import_module(module).router
        assert router.routes
        for route in router.routes:
            if not isinstance(route, APIRoute):
                # Check that every nested router belongs to the feature that mounted it.
                shared = getattr(route, "original_router", None)
                assert shared is not None
                assert id(shared) in shared_routers.get(module, {}), module
                expected_module = shared_routers[module][id(shared)]
                if shared is operation_router:
                    # Source operations are enumerated through their own module below.
                    included_operations += 1
                    continue
                prefix = route.include_context.prefix
                for child in shared.routes:
                    assert isinstance(child, APIRoute)
                    assert child.endpoint.__module__ == expected_module
                    assert child.methods is not None
                    if shared in (
                        quality_module.read_router,
                        quality_module.asset_router,
                    ):
                        assert child.methods == {"GET"}
                    operations.extend(
                        (f"{prefix}{child.path}", method) for method in child.methods
                    )
                included_operations += 1
                continue
            assert route.endpoint.__module__ == module
            assert route.methods is not None
            operations.extend((route.path, method) for method in route.methods)
    # Include separately mounted routers owned by modules already counted above.
    for module, router_name in (
        ("app.data_quality.router", "asset_router"),
        ("app.assets.manual_router", "grants_router"),
        ("app.external_agents.registration_router", "reference_router"),
    ):
        for route in getattr(import_module(module), router_name).routes:
            assert isinstance(route, APIRoute)
            assert route.endpoint.__module__ == module
            assert route.methods is not None
            operations.extend((route.path, method) for method in route.methods)
    assert included_operations == 15
    assert len(operations) == len(set(operations))
    assert {
        ("/glossaries/{glossary_id}/graph", "GET"),
        ("/business-terms/{term_id}/graph", "GET"),
        ("/semantic-search", "POST"),
        ("/entities/{entity_type}/{entity_id}/related", "GET"),
        ("/logical-data-models", "GET"),
        ("/logical-data-models/{logical_data_model_id}/entities", "GET"),
        ("/logical-entities/{logical_entity_id}/attributes", "GET"),
        ("/source-systems/{system_id}/lineage/schedule", "GET"),
        ("/source-systems/{system_id}/lineage/extract", "POST"),
        ("/source-systems/{system_id}/sql-warehouse/extract", "POST"),
        ("/source-asset-moves", "GET"),
    } <= set(operations)
    assert ("/business-terms/{term_id}", "PUT") not in operations
    assert ("/business-terms/{term_id}", "DELETE") not in operations
    assert "BusinessTermWrite" not in app.openapi()["components"]["schemas"]
    schema = app.openapi()
    assert {
        (path, method.upper())
        for path, methods in schema["paths"].items()
        for method in methods
    } == set(operations)


def test_application_starts_and_serves_its_openapi_contract() -> None:
    with TestClient(app) as client:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        assert response.json() == app.openapi()
        assert client.get("/auth/me").status_code == 401
        assert client.get("/domains").status_code == 401
        assert client.get("/logical-data-models").status_code == 401
        assert client.get("/logical-data-models/1/entities").status_code == 401
        assert client.get("/logical-entities/1/attributes").status_code == 401


@pytest.mark.parametrize(
    ("schema_name", "required_fields"),
    [
        ("MarketplaceActivityResponse", {"event_type"}),
        ("BusinessTermResponse", {"archived", "status"}),
        ("DataProductResponse", {"status", "icon"}),
        ("DomainResponse", {"icon"}),
    ],
)
def test_inherited_response_and_update_fields_remain_required(
    schema_name: str, required_fields: set[str]
) -> None:
    schema = app.openapi()["components"]["schemas"][schema_name]
    assert required_fields <= set(schema["required"])
    for field in required_fields:
        assert "default" not in schema["properties"][field]


@pytest.mark.parametrize(
    ("schema_name", "defaults"),
    [
        ("MarketplaceActivityWrite", {"event_type": "view"}),
        ("BusinessTermCreate", {"archived": False, "status": "draft"}),
        ("DataProductCreate", {"status": "published", "icon": "database"}),
        ("DomainWrite", {"icon": "layers-3"}),
    ],
)
def test_create_schema_defaults_remain_available(
    schema_name: str, defaults: dict[str, str | bool]
) -> None:
    schema = app.openapi()["components"]["schemas"][schema_name]
    for field, default in defaults.items():
        assert field not in schema["required"]
        assert schema["properties"][field]["default"] == default


def test_product_partial_update_contract_preserves_omitted_fields() -> None:
    schema = app.openapi()["components"]["schemas"]["DataProductUpdate"]
    assert not schema.get("required")
    assert schema["properties"]["status"].get("default") is None


def test_shared_sessions_preserve_configuration_and_close() -> None:
    from app.core.database.session import get_db

    assert SessionLocal.kw["autoflush"] is False
    assert SessionLocal.kw["expire_on_commit"] is False
    with patch("app.core.database.session.SessionLocal") as factory:
        dependency = get_db()
        assert next(dependency) is factory.return_value.__enter__.return_value
        dependency.close()
        factory.return_value.__exit__.assert_called_once()


def test_configuration_loads_server_dotenv_without_overriding_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Observe the loader call, not the contents of the local configuration.
    with patch("dotenv.load_dotenv") as load_dotenv:
        run_path(str(Path(config.__file__)))
    load_dotenv.assert_called_once_with(Path(__file__).resolve().parents[1] / ".env")
    key = urlsafe_b64encode(b"x" * 32).decode()
    monkeypatch.setenv("ENCRYPTION_KEY", key)
    assert config.encryption_key().get_secret_value() == key
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "TRUE")
    assert config.session_cookie_secure() is True
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    assert config.session_cookie_secure() is False
