"""Authorized, read-only HTTP routes for live Data Management Maturity."""

import logging
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
)
from sqlalchemy import text

from app.agent.admission import GenerationAdmissionDependency
from app.agent.settings import agent_settings
from app.authorization.authentication import resolve_principal
from app.authorization.principal import Principal
from app.core.database.session import SessionLocal
from app.core.dependencies import SESSION_COOKIE, DatabaseSession, get_current_user
from app.core.http_errors import (
    HttpErrorResponse,
    RequestValidationResponse,
)
from app.data_management_maturity import (
    advanced,
    analysis,
    assistant,
    coverage,
    service,
)
from app.data_management_maturity.advanced_schemas import (
    BriefingRequest,
    BriefingResponse,
    ContractDiagnosticsRequest,
    ContractDiagnosticsResponse,
    OverlapRequest,
    OverlapResponse,
    ResponsibilitiesRequest,
    ResponsibilitiesResponse,
    SourcesRequest,
    SourcesResponse,
)
from app.data_management_maturity.assistant_schemas import (
    MaturityAssistantRequest,
    MaturityAssistantResponse,
)
from app.data_management_maturity.assistant_tools import AssistantIdentity
from app.data_management_maturity.definitions import KPIDefinition
from app.data_management_maturity.metric_catalogue import (
    DEFINITIONS as SHARED_DEFINITIONS,
)
from app.data_management_maturity.metric_catalogue import MetricDefinition, MetricId
from app.data_management_maturity.metric_measurement import SharedMetricResult
from app.data_management_maturity.metric_measurement import (
    measure as measure_shared_metric,
)
from app.data_management_maturity.schemas import (
    ContextSectionName,
    DrilldownPage,
    GovernanceContext,
    Overview,
    RecordExplanation,
)
from app.investigations import service as investigations
from app.investigations.contracts import (
    ContinuationPage,
    EvidenceEnvelope,
    InvestigationView,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/data-management-maturity",
    tags=["Data Management Maturity"],
    responses={code: {"model": HttpErrorResponse} for code in (401, 403, 404, 503)},
)
router.responses[422] = {
    "model": RequestValidationResponse | HttpErrorResponse,
    "description": "Request field validation or an unsupported filter.",
}


def get_maturity_reader(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    """Establish a request-local snapshot before authentication's first database read."""
    if session_token is None and authorization is None:
        return resolve_principal(db, session_token, authorization)
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    db.info["data_management_maturity_repeatable_read"] = True
    principal = resolve_principal(db, session_token, authorization)
    service.authorize_evaluation(principal)
    return principal


MaturityReader = Annotated[Principal, Depends(get_maturity_reader)]


@router.get("/metric-catalogue", response_model=list[MetricDefinition])
def read_metric_catalogue(actor: MaturityReader) -> list[MetricDefinition]:
    """Publish the versioned meanings available to authorized maturity readers."""
    service.authorize_evaluation(actor)
    return list(SHARED_DEFINITIONS)


@router.get("/metrics/{metric_id}", response_model=SharedMetricResult)
def read_shared_metric(
    metric_id: MetricId,
    actor: MaturityReader,
    db: DatabaseSession,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
) -> SharedMetricResult:
    """Return one checked current-state result using the common metric contract."""
    return measure_shared_metric(
        db,
        actor,
        metric_id,
        domain_ids=domain_ids,
        include_enterprise_shared=include_enterprise_shared,
        include_unassigned=include_unassigned,
    )


@router.get("/coverage/overview", response_model=coverage.CoverageOverview)
def read_coverage_overview(
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
) -> coverage.CoverageOverview:
    """Read configured Data Quality coverage for the authorized maturity scope."""
    _reject_unknown_parameters(
        request,
        {
            "domain_ids",
            "domain_scope",
            "include_enterprise_shared",
            "include_unassigned",
        },
    )
    _validate_domain_ids(domain_ids)
    _no_store(response)
    return coverage.overview(
        db,
        actor,
        domain_ids=domain_ids,
        domain_scope=domain_scope,
        include_enterprise_shared=include_enterprise_shared,
        include_unassigned=include_unassigned,
    )


@router.get("/coverage/{key}/records", response_model=coverage.CoveragePage)
def read_coverage_records(
    key: coverage.CoverageKey,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
    domain_id: int | None = Query(default=None, gt=0),
    bucket: Literal["enterprise_shared", "unassigned"] | None = None,
    classification: coverage.Classification | None = None,
    gaps_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> coverage.CoveragePage:
    """Page the exact coverage classifications behind a chart or table cell."""
    _reject_unknown_parameters(
        request,
        {
            "domain_ids",
            "domain_scope",
            "include_enterprise_shared",
            "include_unassigned",
            "domain_id",
            "bucket",
            "classification",
            "gaps_only",
            "page",
            "page_size",
        },
    )
    _validate_domain_ids(domain_ids)
    if domain_id is not None and bucket is not None:
        raise HTTPException(422, "Choose either domain_id or bucket")
    _no_store(response)
    return coverage.records(
        db,
        actor,
        key,
        domain_ids=domain_ids,
        domain_scope=domain_scope,
        include_enterprise_shared=include_enterprise_shared,
        include_unassigned=include_unassigned,
        domain_id=domain_id,
        bucket=bucket,
        classification=classification,
        gaps_only=gaps_only,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/coverage/{key}/records/{parent_id}/assets",
    response_model=coverage.CoverageAssetPage,
)
def read_coverage_parent_assets(
    key: Literal[
        "approved_cdes_with_data_quality_coverage_gaps",
        "data_products_with_data_quality_coverage_gaps",
        "source_systems_with_data_quality_coverage_gaps",
    ],
    parent_id: Annotated[int, Path(gt=0)],
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    covered: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> coverage.CoverageAssetPage:
    """Page linked Assets that explain one parent coverage classification."""
    _reject_unknown_parameters(request, {"covered", "page", "page_size"})
    _no_store(response)
    return coverage.parent_assets(
        db, actor, key, parent_id, covered=covered, page=page, page_size=page_size
    )


def get_assistant_identity(
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> AssistantIdentity:
    """Authenticate browser sessions without retaining a database checkout for generation."""
    if authorization is not None:
        raise HTTPException(401, "Use a browser session for maturity conversations")
    with SessionLocal() as db:
        actor = get_current_user(db, session_token)
        service.authorize_evaluation(actor)
        return AssistantIdentity(actor.id, session_token)


AssistantCaller = Annotated[AssistantIdentity, Depends(get_assistant_identity)]


@router.get(
    "/assistant/investigations/{conversation_id}", response_model=InvestigationView
)
def read_assistant_investigation(
    conversation_id: UUID, identity: AssistantCaller, response: Response
) -> InvestigationView:
    """Restore only the owner's compact context after a page reload."""
    _no_store(response)
    return investigations.read_context(
        "maturity", str(conversation_id), identity.principal_id
    )


@router.get(
    "/assistant/investigations/{conversation_id}/evidence/{evidence_id}",
    response_model=EvidenceEnvelope,
)
def read_assistant_evidence(
    conversation_id: UUID,
    evidence_id: UUID,
    identity: AssistantCaller,
    response: Response,
) -> EvidenceEnvelope:
    """Renew permission before a stable receipt is delivered."""
    _no_store(response)
    return investigations.evidence(
        "maturity", str(conversation_id), str(evidence_id), identity.principal_id
    )


@router.post(
    "/assistant/investigations/{conversation_id}/continuations/{reference}",
    response_model=ContinuationPage,
)
def continue_assistant_records(
    conversation_id: UUID,
    reference: UUID,
    identity: AssistantCaller,
    response: Response,
) -> ContinuationPage:
    """Advance the saved checked query without invoking a model."""
    _no_store(response)
    return investigations.continue_records(
        str(conversation_id), str(reference), identity.principal_id
    )


@router.post(
    "/assistant/messages",
    response_model=MaturityAssistantResponse,
    responses={429: {"model": HttpErrorResponse}},
)
async def post_assistant_message(
    body: MaturityAssistantRequest,
    request: Request,
    response: Response,
    identity: AssistantCaller,
    admission: GenerationAdmissionDependency,
) -> MaturityAssistantResponse:
    """Analyze current maturity evidence with bounded server-owned investigation state."""
    _no_store(response)
    settings = agent_settings()
    model = getattr(request.app.state, "agent_model", None)
    if not settings.ready or model is None:
        correlation = uuid4().hex
        category = (
            "disabled"
            if not settings.enabled
            else "missing_credentials"
            if not settings.ready
            else "model_unregistered"
        )
        logger.warning(
            "event=maturity_assistant_unavailable correlation_id=%s category=%s",
            correlation,
            category,
        )
        raise HTTPException(
            503,
            "Marketplace AI is unavailable. Ask an administrator to check provider "
            f"readiness. Reference: {correlation}",
        )
    await admission.acquire(identity.principal_id, settings)
    return await assistant.respond(body, identity, settings, model, admission)


def _reject_unknown_parameters(request: Request, allowed: set[str]) -> None:
    """Keep unknown and historical-period filters from being silently ignored."""
    unknown = set(request.query_params.keys()) - allowed
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported query parameter: {sorted(unknown)[0]}",
        )


def _validate_domain_ids(domain_ids: list[int] | None) -> None:
    """Require positive MySQL-compatible identifiers before reading catalogue data."""
    if domain_ids is not None and any(
        domain_id < 1 or domain_id > 2_147_483_647 for domain_id in domain_ids
    ):
        raise HTTPException(422, "domain_ids must contain positive 32-bit identifiers")


def _no_store(response: Response) -> None:
    """Prevent caches from retaining privileged maturity measurements."""
    response.headers["Cache-Control"] = "no-store"


@router.post("/analysis/overlap", response_model=OverlapResponse)
def read_overlapping_gaps(
    body: OverlapRequest,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
) -> OverlapResponse:
    """Find SQL-evaluated overlapping gaps, never a new KPI or score."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return advanced.find_overlapping_maturity_gaps(db, actor, body)


@router.post("/analysis/sources", response_model=SourcesResponse)
def read_source_summary(
    body: SourcesRequest,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
) -> SourcesResponse:
    """Compare exact eligible Asset gaps by their authoritative Source System."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return advanced.summarize_maturity_by_source_system(db, actor, body)


@router.post(
    "/analysis/contract-diagnostics", response_model=ContractDiagnosticsResponse
)
def read_contract_diagnostics(
    body: ContractDiagnosticsRequest,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
) -> ContractDiagnosticsResponse:
    """Read non-additive contractual evidence categories for uncovered Products."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return advanced.summarize_contract_coverage_gaps(db, actor, body)


@router.post("/analysis/responsibilities", response_model=ResponsibilitiesResponse)
def read_responsibilities(
    body: ResponsibilitiesRequest,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
) -> ResponsibilitiesResponse:
    """Resolve a bounded batch of finding-related responsibility assignments."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return advanced.get_maturity_responsibility_context(db, actor, body)


@router.post("/analysis/briefing", response_model=BriefingResponse)
def read_domain_briefing(
    body: BriefingRequest,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
) -> BriefingResponse:
    """Prepare a bounded deterministic review receipt without a model call."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return advanced.prepare_domain_maturity_briefing(db, actor, body)


@router.get(
    "/overview",
    response_model=Overview,
    summary="Read the live Data Management Maturity overview",
    description=(
        "Returns selected versioned KPI definitions, count-based summary metrics, "
        "directly attributed Data Domain rows, requested special buckets, resolved "
        "filters, and one current evaluation timestamp/date. This endpoint is "
        "available only to enabled administrators, explicitly assigned central "
        "Data Stewards, or explicitly authorized agents, including in public "
        "catalogue mode. Repeated `domain_ids` select direct domains by default; "
        "`domain_scope=descendants` includes each descendant as its own row without "
        "rolling counts into ancestors. With no domain filter, both special buckets "
        "are included by default; with a domain filter, request them explicitly. "
        "Percentages are calculated from the returned disjoint counts and rounded "
        "half-up to one decimal place. The response is live and is not historical."
    ),
)
def read_overview(
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    kpi_keys: Annotated[list[str] | None, Query()] = None,
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
) -> Overview:
    """Return one complete dashboard payload from a repeatable-read evaluation."""
    _reject_unknown_parameters(
        request,
        {
            "domain_ids",
            "domain_scope",
            "kpi_keys",
            "include_enterprise_shared",
            "include_unassigned",
        },
    )
    _validate_domain_ids(domain_ids)
    _no_store(response)
    return service.get_overview(
        db,
        actor,
        domain_ids=domain_ids,
        domain_scope=domain_scope,
        kpi_keys=kpi_keys,
        include_enterprise_shared=include_enterprise_shared,
        include_unassigned=include_unassigned,
    )


@router.get(
    "/kpis",
    response_model=list[KPIDefinition],
    summary="List Data Management Maturity KPI definitions",
    description=(
        "Returns the exact versioned definition objects embedded in the overview. "
        "Enabled administrators and explicitly authorized central readers only; "
        "public catalogue mode does not change this policy."
    ),
)
def read_definitions(
    request: Request, response: Response, actor: MaturityReader
) -> list[KPIDefinition]:
    """Expose the versioned registry without running measurement queries."""
    _reject_unknown_parameters(request, set())
    _no_store(response)
    return service.list_definitions(actor)


@router.get(
    "/kpis/{kpi_key}/records",
    response_model=DrilldownPage,
    summary="Read a KPI numerator or denominator page",
    description=(
        "Re-evaluates one KPI using the same eligibility, numerator, domain, and "
        "bucket predicates as the overview. `population=numerator` returns gaps "
        "(or approved CDEs); `population=denominator` returns all eligible records "
        "and marks numerator membership. A single `domain_id` or `bucket` can "
        "narrow the resolved summary scope. Pages are ordered by display name then "
        "entity ID, with a maximum page size of 100. A later request may reflect "
        "newer current-state data than an earlier overview."
    ),
)
def read_records(
    kpi_key: str,
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    population: Literal["numerator", "denominator"] = "numerator",
    domain_ids: Annotated[list[int] | None, Query()] = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
    domain_id: int | None = Query(default=None, gt=0, le=2_147_483_647),
    bucket: Literal["enterprise_shared", "unassigned"] | None = None,
    source_system_ids: Annotated[list[int] | None, Query()] = None,
    source_unassigned: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> DrilldownPage:
    """Return minimal, stable, and bounded entity summaries."""
    _reject_unknown_parameters(
        request,
        {
            "population",
            "domain_ids",
            "domain_scope",
            "include_enterprise_shared",
            "include_unassigned",
            "domain_id",
            "bucket",
            "page",
            "page_size",
            "source_system_ids",
            "source_unassigned",
        },
    )
    _validate_domain_ids(domain_ids)
    _no_store(response)
    return service.get_records(
        db,
        actor,
        kpi_key,
        population=population,
        domain_ids=domain_ids,
        domain_scope=domain_scope,
        include_enterprise_shared=include_enterprise_shared,
        include_unassigned=include_unassigned,
        domain_id=domain_id,
        bucket=bucket,
        page=page,
        page_size=page_size,
        source_system_ids=source_system_ids,
        source_unassigned=source_unassigned,
    )


@router.get(
    "/kpis/{kpi_key}/records/{entity_id}/explanation",
    response_model=RecordExplanation,
    summary="Explain one record's deterministic KPI evaluation",
)
def read_record_explanation(
    kpi_key: str,
    entity_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
) -> RecordExplanation:
    """Expose the current predicate outcome with bounded evidence."""
    _reject_unknown_parameters(request, {"offset", "limit"})
    _no_store(response)
    return analysis.explain_record(
        db, actor, kpi_key, entity_id, offset=offset, limit=limit
    )


@router.get(
    "/entities/{entity_type}/{entity_id}/context",
    response_model=GovernanceContext,
    summary="Read bounded governance context for one entity",
)
def read_governance_context(
    entity_type: Literal[
        "use_case", "data_product", "data_asset", "critical_data_element"
    ],
    entity_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
    request: Request,
    response: Response,
    actor: MaturityReader,
    db: DatabaseSession,
    sections: Annotated[list[ContextSectionName] | None, Query()] = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
) -> GovernanceContext:
    """Return a compact entity identity unless bounded sections are requested."""
    _reject_unknown_parameters(request, {"sections", "offset", "limit"})
    _no_store(response)
    return analysis.get_governance_context(
        db,
        actor,
        entity_type,
        entity_id,
        sections=sections,
        offset=offset,
        limit=limit,
    )
