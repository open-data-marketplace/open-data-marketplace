from contextlib import asynccontextmanager

import structlog
from fastapi import Depends, FastAPI
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.audit.request_scope import begin_request, current_scope, end_request
from app.audit.security import record_security_event
from app.connectors.egress import source_egress_policy
from app.core.database import model_registry  # noqa: F401
from app.core.identity import PRODUCT_DESCRIPTION, PRODUCT_NAME, PRODUCT_TAGLINE

# isort: split
from app.activity.router import router as activity_router
from app.agent.router import router as agent_router
from app.agent.service import agent_lifespan
from app.application_domains.router import router as application_domains_router
from app.assets.definition_router import router as asset_definitions_router
from app.assets.domain_move import router as asset_domain_move_router
from app.assets.lineage_import_router import router as lineage_import_router
from app.assets.manual_router import grants_router as manual_asset_grants_router
from app.assets.manual_router import router as manual_assets_router
from app.assets.manual_workbook_router import router as manual_workbook_router
from app.assets.router import router as assets_router
from app.audit.router import router as audit_router
from app.authorization.experience_access import require_guest_experience
from app.authorization.router import router as authorization_router
from app.branding.router import router as branding_router
from app.business_rules.router import router as business_rules_router
from app.business_terms.router import router as business_terms_router
from app.business_values.router import router as business_values_router
from app.classifications.router import router as classifications_router
from app.comments.router import router as comments_router
from app.core.config import (
    EncryptionConfigurationError,
    access_settings,
    client_dist_directory,
    encryption_key,
    registration_enabled,
)
from app.core.csrf import CsrfMiddleware
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal, engine
from app.core.frontend import mount_client
from app.core.http_errors import safe_request_validation_error
from app.core.logging import (
    configure_callback_logging,
    configure_http_logging,
    configure_logging,
    configure_native_uvicorn_logging,
)
from app.core.outbound_http import initialize_outbound_tls
from app.core.public_config import router as public_config_router
from app.core.rate_limiting import RateLimitMiddleware, request_throttle
from app.core.request_body import RequestBodyLimitMiddleware
from app.core.request_logging import (
    REQUEST_ID,
    RequestLoggingMiddleware,
    request_error_response,
)
from app.core.security_headers import BrowserSecurityHeadersMiddleware
from app.critical_data_elements.router import router as critical_data_elements_router
from app.data_issues.evidence_storage import evidence_storage_settings
from app.data_issues.router import router as data_issues_router
from app.data_management_maturity.router import (
    router as data_management_maturity_router,
)
from app.data_products.favorites import router as data_product_favorites_router
from app.data_products.publication_router import router as product_publications_router
from app.data_products.review_worker import product_review_worker_lifespan
from app.data_products.router import router as data_products_router
from app.data_quality.router import asset_router as data_quality_asset_router
from app.data_quality.router import router as data_quality_router
from app.data_use_contracts.router import router as data_use_contracts_router
from app.discovery.router import router as public_discovery_router
from app.domains.router import router as domains_router
from app.external_agents.registration_router import (
    reference_router as mcp_reference_router,
)
from app.external_agents.registration_router import (
    router as external_agent_registrations_router,
)
from app.external_agents.router import router as external_agents_router
from app.external_applications.asset_router import router as application_assets_router
from app.external_applications.catalog_router import (
    router as application_catalog_router,
)
from app.external_applications.graph_router import router as application_graph_router
from app.external_applications.issue_router import router as application_issue_router
from app.external_applications.openapi import configure_application_openapi
from app.external_applications.quality_router import (
    router as application_quality_router,
)
from app.external_applications.router import router as external_applications_router
from app.external_applications.scan_router import router as application_scan_router
from app.glossaries.ai_mapping.router import router as ai_mapping_router
from app.glossaries.ai_mapping.worker_supervisor import ai_mapping_worker_lifespan
from app.glossaries.collection_mapping.router import router as collection_mapping_router
from app.glossaries.excel.router import router as glossary_excel_router
from app.glossaries.router import router as glossaries_router
from app.logical_data_models.ai_mapping.router import router as physical_mapping_router
from app.logical_data_models.router import router as logical_data_models_router
from app.markdown.router import MarkdownNegotiationMiddleware
from app.markdown.router import router as markdown_router
from app.mcp.config import settings as mcp_settings
from app.mcp.http import McpOriginProtection
from app.mcp.log_router import router as mcp_log_router
from app.mcp.tools import mcp_app
from app.relationships.router import router as relationships_router
from app.search.router import router as search_router
from app.semantic_index.administration.router import router as semantic_services_router
from app.semantic_index.administration.runtime import SemanticServiceController
from app.semantic_index.indexing.background import BackgroundSemanticIndexing
from app.semantic_index.indexing.settings import worker_settings
from app.semantic_index.model_runtime.lifecycle import model_lifespan
from app.semantic_index.retrieval.router import router as retrieval_router
from app.source_systems.filter_group_router import router as filter_group_router
from app.source_systems.lineage_router import router as source_lineage_router
from app.source_systems.router import router as source_systems_router
from app.source_systems.scan_router import router as scan_router
from app.source_systems.worker_supervisor import metadata_worker_lifespan
from app.tags.router import router as tags_router
from app.taxonomy.router import router as taxonomy_router
from app.unity_catalog.views import unity_view_lifespan
from app.use_cases.router import router as use_cases_router
from app.users.oidc_router import router as oidc_router
from app.users.oidc_settings import auth_settings
from app.users.router import router as users_router

# Protect access logs even when a process supervisor explicitly disables ASGI lifespan handling.
configure_callback_logging()
if configure_native_uvicorn_logging():
    configure_http_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Starlette reports lifespan failures as preformatted text. Capture safe frames before it does.
    configure_logging()
    configure_http_logging()
    try:
        async with _application_resources(app):
            yield
    except Exception:
        structlog.get_logger(__name__).exception(
            "application.lifespan_failed", component="api"
        )
        raise


@asynccontextmanager
async def _application_resources(app: FastAPI):
    # Initialize shared resources only after the process can safely report startup failures.
    initialize_outbound_tls()
    source_egress_policy()
    auth_settings()
    access_settings()
    registration_enabled()
    evidence_storage_settings()
    # Sessions and saved credentials need the deployment's existing key before serving any requests.
    try:
        encryption_key()
    except EncryptionConfigurationError:
        raise RuntimeError(
            "Server startup aborted: ENCRYPTION_KEY is missing or invalid. "
            "Set ENCRYPTION_KEY in server/.env or the server environment to a "
            "URL-safe base64-encoded 32-byte Fernet key, then restart the server. "
            "For an existing installation, restore its original key to preserve "
            "access to encrypted credentials. For a new installation, follow "
            "the key-generation instructions in docs/installation.md."
        ) from None
    # Reject invalid traffic limits before any services start accepting requests.
    request_throttle()
    # Block every application service until the configured database matches this release.
    await run_in_threadpool(require_current_revision)
    # Share provider and retrieval resources across all authenticated conversations.
    async with agent_lifespan(app), model_lifespan(mcp_app.lifespan)(app):
        # Mounted MCP requests use their own application object; share the existing semantic runtime explicitly.
        mcp_app.state.marketplace_state = app.state
        # Explicit settings starts are supervised only for the lifetime of this API process.
        indexing_settings = worker_settings()
        background_indexing = BackgroundSemanticIndexing(
            SessionLocal,
            engine,
            app.state.embedding_service,
            indexing_settings,
            manager=app.state.embedding_model_manager,
        )
        controller = SemanticServiceController(
            SessionLocal,
            app.state.embedding_model_manager,
            app.state.embedding_service,
            app.state.semantic_vector_store,
            indexing_settings,
            background=background_indexing,
        )
        app.state.semantic_service_controller = controller
        try:
            # Scans, mappings and Product reviews use independent worker processes.
            async with (
                unity_view_lifespan(),
                metadata_worker_lifespan() as metadata_worker,
                ai_mapping_worker_lifespan() as ai_mapping_worker,
                product_review_worker_lifespan(),
            ):
                app.state.metadata_worker_supervisor = metadata_worker
                app.state.ai_mapping_worker_supervisor = ai_mapping_worker
                background_indexing.start()
                yield
        finally:
            await controller.close()


app = FastAPI(
    title=f"{PRODUCT_NAME} API",
    description=f"{PRODUCT_TAGLINE} {PRODUCT_DESCRIPTION}",
    lifespan=lifespan,
    dependencies=[Depends(require_guest_experience)],
)
app.add_exception_handler(RequestValidationError, safe_request_validation_error)
app.add_exception_handler(500, request_error_response)
app.add_middleware(MarkdownNegotiationMiddleware)


@app.middleware("http")
async def bind_audit_request_scope(request, call_next):
    """Share the operational request ID with existing audit actors and refusals."""
    token = begin_request(request.scope["state"][REQUEST_ID])
    try:
        return await call_next(request)
    finally:
        end_request(token)


@app.exception_handler(StarletteHTTPException)
async def audited_http_exception(request, exc):
    """Keep independent evidence of refused access without changing the response."""
    if exc.status_code in (401, 403):
        scope = current_scope()
        if scope is None or not scope.recorded:
            denied = exc.status_code == 403
            await run_in_threadpool(
                record_security_event,
                "authorize" if denied else "authenticate",
                "forbidden" if denied else "not_authenticated",
                outcome="denied" if denied else "failure",
                metadata={"method": request.method, "route": _route_template(request)},
            )
    return await http_exception_handler(request, exc)


def _route_template(request) -> str:
    # The route template never contains identifiers or query strings.
    route = request.scope.get("route")
    return str(getattr(route, "path", "unmatched"))[:200]


@app.middleware("http")
async def prevent_maturity_response_caching(request, call_next):
    """Keep privileged administration and maturity responses out of browser caches."""
    response = await call_next(request)
    if request.url.path.startswith(
        (
            "/data-management-maturity/",
            "/api/data-management-maturity/",
            "/admin/audit-log",
            "/api/admin/audit-log",
        )
    ):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health", include_in_schema=False)
async def health() -> JSONResponse:
    # Azure probes API availability without credentials or dependency calls.
    return JSONResponse(
        content={"status": "healthy"},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/ready", include_in_schema=False)
def readiness() -> JSONResponse:
    # Dependency failures leave liveness intact and recover on the next bounded probe.
    from app.core.container_runtime import database_ready

    ready = database_ready()
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "database": ready},
        headers={"Cache-Control": "no-store"},
    )


app.include_router(public_config_router)
app.include_router(branding_router)
app.include_router(public_discovery_router)
app.include_router(markdown_router)
app.include_router(agent_router)
app.include_router(authorization_router)
app.include_router(users_router)
app.include_router(oidc_router)
app.add_middleware(CsrfMiddleware)
app.add_middleware(RateLimitMiddleware, mcp_path=mcp_settings.path)
app.add_middleware(RequestBodyLimitMiddleware)
# Guard MCP aliases and slash redirects too, before routing or any session/protocol processing.
app.add_middleware(
    McpOriginProtection,
    mcp_path=mcp_settings.path,
    allowed_hosts=mcp_settings.allowed_hosts,
    allowed_origins=mcp_settings.allowed_origins,
)
app.include_router(external_agents_router)
app.include_router(external_agent_registrations_router)
app.include_router(mcp_reference_router)
app.include_router(external_applications_router)
app.include_router(application_assets_router)
app.include_router(application_catalog_router)
app.include_router(application_graph_router)
app.include_router(application_issue_router)
app.include_router(application_scan_router)
app.include_router(application_quality_router)
app.include_router(audit_router)
app.include_router(mcp_log_router)
app.include_router(semantic_services_router)
app.include_router(domains_router)
app.include_router(application_domains_router)
app.include_router(glossaries_router)
app.include_router(ai_mapping_router)
app.include_router(collection_mapping_router)
app.include_router(physical_mapping_router)
app.include_router(glossary_excel_router)
app.include_router(logical_data_models_router)
app.include_router(business_rules_router)
app.include_router(business_terms_router)
app.include_router(relationships_router)
app.include_router(search_router)
app.include_router(retrieval_router)
app.include_router(data_products_router)
app.include_router(product_publications_router)
app.include_router(data_issues_router)
app.include_router(data_quality_router)
app.include_router(data_quality_asset_router)
app.include_router(data_product_favorites_router)
app.include_router(data_use_contracts_router)
app.include_router(use_cases_router)
app.include_router(business_values_router)
app.include_router(activity_router)
app.include_router(tags_router)
app.include_router(comments_router)
app.include_router(critical_data_elements_router)
app.include_router(classifications_router)
app.include_router(taxonomy_router)
app.include_router(data_management_maturity_router)
app.include_router(assets_router)
app.include_router(asset_domain_move_router)
app.include_router(manual_assets_router)
app.include_router(manual_workbook_router)
app.include_router(manual_asset_grants_router)
app.include_router(asset_definitions_router)
app.include_router(lineage_import_router)
app.include_router(source_systems_router)
# Register scan APIs before the client fallback so authorized operations reach the backend.
app.include_router(filter_group_router)
app.include_router(source_lineage_router)
app.include_router(scan_router)

# The generated contract and registration form describe the same reviewed application capabilities.
configure_application_openapi(app)
app.mount(mcp_settings.path, mcp_app)
mount_client(app, client_dist_directory())

# Register last so the receipt surrounds all user middleware, including early security refusals.
app.add_middleware(BrowserSecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware, mcp_app=mcp_app)
