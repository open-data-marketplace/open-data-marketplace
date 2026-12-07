"""Thin native reads over existing checked services and existing investigation receipts."""

from typing import Literal

from agents import FunctionTool, RunContextWrapper, function_tool
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.agent import catalogue_evidence
from app.agent.catalogue_evidence import CatalogueSelector
from app.core.database.session import SessionLocal
from app.critical_data_elements import service as cdes
from app.data_management_maturity import analysis
from app.data_management_maturity import service as maturity
from app.data_management_maturity.advanced import (
    get_maturity_responsibility_context as responsibility,
)
from app.data_management_maturity.advanced_schemas import (
    EntityReference,
    ResponsibilitiesRequest,
)
from app.data_management_maturity.assistant_schemas import ExplanationBlock
from app.investigations import composition
from app.investigations import service as receipts
from app.mcp import navigation
from app.mcp import service as catalogue
from app.mcp.asset_quality import AssetQualityInput
from app.mcp.maturity_schemas import (
    ExplainMaturityRecordInput,
    MaturityOverviewInput,
    MaturityRecordsInput,
)
from app.mcp.naming import canonical_native_tools
from app.mcp.schemas import GetAssetInput, SearchCriticalDataElementsInput
from app.semantic_index.indexing.resources import offload
from app.users.model import User


class CDEInput(SearchCriticalDataElementsInput):
    # Small discovery pages leave room for explicit mappings and checked coverage in the same turn.
    limit: int = Field(default=5, ge=1, le=5)


class AssetEvidenceInput(AssetQualityInput):
    # Compact pages leave context for cited synthesis and subsequent investigation steps.
    limit: int = Field(default=5, ge=1, le=5)


class ChecksInput(navigation.QualityChecksInput):
    # A bounded check window never claims complete Asset coverage when another page exists.
    limit: int = Field(default=5, ge=1, le=5)


class HistoryInput(navigation.QualityHistoryInput):
    # History contains this Check's results, not sibling results from a shared execution.
    limit: int = Field(default=5, ge=1, le=5)


class IssueInput(navigation.IssueSearchInput):
    # Search retains the authoritative issue read policy and conjunctive filters.
    limit: int = Field(default=5, ge=1, le=5)


class RecordsInput(MaturityRecordsInput):
    # Continuation descriptors support the existing five-record maximum without changing defaults.
    page_size: int = Field(default=5, ge=1, le=5)


class ExplanationInput(ExplainMaturityRecordInput):
    # Supporting evidence is independently paginated and bounded.
    limit: int = Field(default=5, ge=1, le=5)


class ResponsibilityInput(BaseModel):
    # Resolve a few already identified findings, rather than exporting a people directory.
    model_config = ConfigDict(extra="forbid")
    entities: list[EntityReference] = Field(min_length=1, max_length=5)


def actor(db, state):
    # Live identity is checked again inside the service session, after SDK visibility filtering.
    user = db.get(User, state.principal.principal_id)
    if user is None or user.is_disabled:
        raise HTTPException(401, "Not authenticated")
    return user


def scoped(state, request):
    # Root analytical scope does not filter related evidence by its potentially different domain.
    scope = state.investigation.explicit_scope or state.investigation.page_context
    if not scope:
        return request
    values = {
        key: value
        for key, value in scope.model_dump().items()
        if key in type(request).model_fields
    }
    return request.model_copy(update=values)


def remember(state, identity, continuation: str | None | Literal[False] = False):
    # Receipts survive narrative failure in the existing owner-bound conversation.
    state.new_evidence_refs.append(identity)
    state.investigation.evidence_refs.append(identity)
    if continuation is not False:
        state.investigation.active_finding_set = continuation


def sources(principal, db, identities):
    # CDE observations cite their checked Term identity; CDE IDs remain typed navigation metadata.
    from app.agent.tools import load_sources

    user = db.get(User, principal.principal_id)
    if user is None or user.is_disabled:
        raise HTTPException(401, "Not authenticated")
    canonical = []
    for kind, identity in identities:
        if kind == "critical_data_element":
            row = cdes.read(db, user, identity)
            kind, identity = "business_term", row.business_term_id
        canonical.append((kind, identity))
    canonical = list(dict.fromkeys(canonical))
    current = load_sources(canonical, principal)
    if len(current) != len(canonical):
        raise HTTPException(404, "Information not found or unavailable")
    return current


async def term_details(state, identity: int, offset: int = 0):
    # One bounded get returns the Term, explicit mappings and independently readable Asset cards.
    from app.agent.tools import check_budget

    async with state.lock:
        check_budget(state)

        def read():
            result, reference = catalogue_evidence.capture(
                state.conversation_id,
                state.principal.principal_id,
                CatalogueSelector(
                    operation="term", identities=[identity], offset=offset
                ),
            )
            with SessionLocal() as db:
                refs = [("business_term", identity)] + [
                    ("data_asset", row["asset_id"]) for row in result["mapped_assets"]
                ]
                return result, reference, sources(state.principal, db, refs)

        result, reference, cards = await offload(read)
        remember(state, reference)
        return state.assemble(
            cards, metadata={"term": result, "evidence_id": reference}
        )


def tool_registry() -> list[FunctionTool]:
    # Explicit adapters keep callable contracts finite; no production MCP execution bridge is used.
    from app.agent.tools import AgentContext, check_budget, safe_tool_error

    @function_tool(failure_error_function=safe_tool_error)
    async def data_quality_get_asset(
        ctx: RunContextWrapper[AgentContext], input: AssetEvidenceInput
    ) -> str:
        """Inspect authoritative quality for an exact asset_id from an Asset source card: direct versus descendant score/RAG, monitoring gaps, failure-first checks, recorded history, explicit Term/CDE mappings and authorized direct Issues. Cite the Asset source and evidence_id. Repeat offset=next_offset for partial sections. Configured coverage never proves passing quality; null is not zero. Critical failure can force Red despite a high numeric score. Stored direct daily points are not daily executions or a direction classification."""
        state = ctx.context
        async with state.lock:
            check_budget(state)

            def read():
                # The returned observation is exactly the checked value fingerprinted by its receipt.
                result, ref = composition.capture_navigation_result(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "data_quality_get_asset",
                    composition.Selectors.model_validate(input.model_dump()),
                )
                with SessionLocal() as db:
                    cards = sources(
                        state.principal, db, [("data_asset", input.asset_id)]
                    )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "asset_quality": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def data_quality_list_checks(
        ctx: RunContextWrapper[AgentContext], input: ChecksInput
    ) -> str:
        """List one authorized Asset's checks, definitions, current outcomes and measured latest results. Get data_asset_id from Product/Term/Asset source cards. Use items[].id with data_quality_get_check_history; follow next_offset using the same filters. Cite the Asset source. A check name or configured coverage never establishes failure or freshness."""
        state = ctx.context
        async with state.lock:
            check_budget(state)

            def read():
                with SessionLocal() as db:
                    user = actor(db, state)
                    result = navigation.list_checks(db, user, input)
                    cards = sources(
                        state.principal, db, [("data_asset", input.data_asset_id)]
                    )
                ref = composition.capture_navigation(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "data_quality_list_checks",
                    composition.Selectors.model_validate(input.model_dump()),
                )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={"checks": result.model_dump(mode="json"), "evidence_id": ref},
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def data_quality_get_check_history(
        ctx: RunContextWrapper[AgentContext], input: HistoryInput
    ) -> str:
        """Read bounded execution/result history for a Check ID returned by data_quality_list_checks. Returns timestamps, outcome, actual values, thresholds and current check status; historical failures do not establish current failure. Cite the associated Asset. Follow next_offset; an empty history is not proof the configured check ran."""
        state = ctx.context
        async with state.lock:
            check_budget(state)

            def read():
                with SessionLocal() as db:
                    result = navigation.check_history(db, actor(db, state), input)
                    cards = sources(
                        state.principal, db, [("data_asset", result.check.asset_id)]
                    )
                ref = composition.capture_navigation(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "data_quality_get_check_history",
                    composition.Selectors.model_validate(input.model_dump()),
                )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "history": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def search_critical_data_elements(
        ctx: RunContextWrapper[AgentContext], input: CDEInput
    ) -> str:
        """Discover authorized CDE designations with stable CDE and business_term_id identities, lifecycle, scope and pagination. Cite each returned Business Term for its designation. Pass business_term_id to business_term_get(entity_id) for explicit mapped Assets, then data_quality_list_checks. Use data_management_get_metric for the authoritative approved-CDE coverage headline; do not substitute legacy Product-derived coverage or infer execution from configuration."""
        state = ctx.context
        async with state.lock:
            check_budget(state)
            request = scoped(state, input)

            def read():
                with SessionLocal() as db:
                    result = catalogue.search_critical_data_elements(
                        request, db, actor(db, state)
                    )
                    cards = sources(
                        state.principal,
                        db,
                        [("critical_data_element", row.id) for row in result.items],
                    )
                ref = None
                if result.items:
                    _, ref = catalogue_evidence.capture(
                        state.conversation_id,
                        state.principal.principal_id,
                        CatalogueSelector(
                            operation="cdes",
                            identities=[row.id for row in result.items],
                        ),
                    )
                return result, ref, cards

            result, ref, cards = await offload(read)
            if ref:
                remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "designations": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def get_asset(
        ctx: RunContextWrapper[AgentContext], input: GetAssetInput
    ) -> str:
        """Read an exact authorized Asset returned by Product links, explicit Term mappings or Issue subjects. Returns schema context and effective ownership without credentials. Cite data_asset:ID; use data_quality_list_checks(data_asset_id) for configured checks and history. Asset ownership is distinct from Product ownership; missing direct assignment is not missing effective ownership."""
        state = ctx.context
        async with state.lock:
            check_budget(state)

            def read():
                result, ref = catalogue_evidence.capture(
                    state.conversation_id,
                    state.principal.principal_id,
                    CatalogueSelector(operation="asset", identities=[input.asset_id]),
                )
                with SessionLocal() as db:
                    return (
                        result,
                        ref,
                        sources(state.principal, db, [("data_asset", input.asset_id)]),
                    )

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(cards, metadata={"asset": result, "evidence_id": ref})

    @function_tool(failure_error_function=safe_tool_error)
    async def data_issue_search(
        ctx: RunContextWrapper[AgentContext], input: IssueInput
    ) -> str:
        """Discover issues visible to this User, filtered by query/domain/severity/status or a typed affected entity. Root scope selects issues, not authorization to linked subjects. Returns bounded issue identities; cite their issue sources and call get_data_issue(issue_id) for authorized subjects/lifecycle/impact. Follow next_offset with identical filters. Search never grants access or exposes hidden totals."""
        state = ctx.context
        async with state.lock:
            check_budget(state)
            request = input
            scope = (
                state.investigation.explicit_scope or state.investigation.page_context
            )
            if scope and scope.domain_ids:
                if len(scope.domain_ids) != 1:
                    raise ValueError("Choose one domain for this issue search")
                request = input.model_copy(
                    update={"data_domain_id": scope.domain_ids[0]}
                )

            def read():
                with SessionLocal() as db:
                    result = navigation.search_issues(db, actor(db, state), request)
                return result, [row.id for row in result.items]

            result, identities = await offload(read)
            state.known_issue_ids.update(identities)
            cards = []
            for identity in identities:

                def observe(identity=identity):
                    from app.agent.tools import observe_issue
                    from app.data_issues import service as issues

                    with SessionLocal() as db:
                        issue = issues.read_issue(db, actor(db, state), identity)
                    return observe_issue(state, issue)

                source, receipt = await offload(observe)
                remember(state, receipt.evidence_id)
                cards.append(source)
            return state.assemble(
                cards, metadata={"issues": result.model_dump(mode="json")}
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def get_maturity_overview(
        ctx: RunContextWrapper[AgentContext], input: MaturityOverviewInput
    ) -> str:
        """Measure registered maturity KPIs for the current root-domain scope. Requires maturity-read permission. Returns definitions, exact summary/domain metrics, applied scope and limitations; no overall invented maturity score. Use data_management_list_maturity_records with a returned KPI key to inspect a gap, then data_management_analyze_maturity_record and responsibility context."""
        state = ctx.context
        async with state.lock:
            check_budget(state)
            request = scoped(state, input)

            def read():
                with SessionLocal() as db:
                    result = maturity.get_overview(
                        db, actor(db, state), **request.model_dump()
                    )
                    cards = sources(
                        state.principal,
                        db,
                        [
                            ("data_domain", row.attribution.domain_id)
                            for row in result.rows
                            if row.attribution.domain_id is not None
                        ],
                    )
                ref = composition.capture_analysis(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "data_management_get_maturity",
                    request,
                    result,
                )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "overview": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def list_maturity_records(
        ctx: RunContextWrapper[AgentContext], input: RecordsInput
    ) -> str:
        """List a bounded numerator/denominator page for a KPI from data_management_get_maturity. Numerators are governance gaps except approved_cdes. Applies current root scope; counts do not imply every example is returned. Receipts preserve ordering and continuation. Pass a returned record ID and the same kpi_key to data_management_analyze_maturity_record; do not infer effective ownership from direct assignments."""
        state = ctx.context
        async with state.lock:
            check_budget(state)
            request = scoped(state, input)

            def read():
                with SessionLocal() as db:
                    result = maturity.get_records(
                        db, actor(db, state), **request.model_dump()
                    )
                    cards = sources(
                        state.principal,
                        db,
                        [
                            (result.definition.entity_type, row.id)
                            for row in result.records
                        ],
                    )
                ref, next_ref = receipts.capture_records(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    result,
                )
                return result, ref, next_ref, cards

            result, ref, next_ref, cards = await offload(read)
            remember(state, ref, next_ref)
            return state.assemble(
                cards,
                metadata={
                    "page": result.model_dump(mode="json"),
                    "evidence_id": ref,
                    "continuation_ref": next_ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def explain_maturity_record(
        ctx: RunContextWrapper[AgentContext], input: ExplanationInput
    ) -> str:
        """Explain a record ID returned by data_management_list_maturity_records using the identical KPI definition. Checked evidence establishes eligibility, gap membership, relationships and caveats; page further supporting evidence with offset. Requires current maturity and resource-read permission. Cite the record; data_management_get_responsibilities resolves established ownership without guessing an assignee."""
        state = ctx.context
        async with state.lock:
            check_budget(state)

            def read():
                with SessionLocal() as db:
                    result = analysis.explain_record(
                        db, actor(db, state), **input.model_dump()
                    )
                    cards = sources(
                        state.principal,
                        db,
                        [(result.entity.entity_type, result.entity.entity_id)],
                    )
                ref = receipts.capture_checked_block(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "maturity_explanation",
                    ExplanationBlock(data=result).model_dump(mode="json"),
                )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "explanation": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    @function_tool(failure_error_function=safe_tool_error)
    async def get_maturity_responsibility_context(
        ctx: RunContextWrapper[AgentContext], input: ResponsibilityInput
    ) -> str:
        """Resolve effective accountable owners and supporting responsibilities for up to five known findings. Requires maturity read; independently checks each resource. Keep root scope while allowing authorized cross-domain evidence. Returns enabled/disabled, direct/inherited/conflicting assignments; supporting custodians/stewards are not automatically accountable owners. Never proposes or writes assignments."""
        state = ctx.context
        async with state.lock:
            check_budget(state)
            request = ResponsibilitiesRequest(entities=input.entities)

            def read():
                with SessionLocal() as db:
                    user = actor(db, state)
                    cards = sources(
                        state.principal,
                        db,
                        [(row.entity_type, row.entity_id) for row in request.entities],
                    )
                    result = responsibility(db, user, request)
                ref = composition.capture_analysis(
                    "general",
                    state.conversation_id,
                    state.principal.principal_id,
                    "data_management_get_responsibilities",
                    request,
                    result,
                )
                return result, ref, cards

            result, ref, cards = await offload(read)
            remember(state, ref)
            return state.assemble(
                cards,
                metadata={
                    "responsibility": result.model_dump(mode="json"),
                    "evidence_id": ref,
                },
            )

    return canonical_native_tools(
        [
            data_quality_get_asset,
            data_quality_list_checks,
            data_quality_get_check_history,
            search_critical_data_elements,
            get_asset,
            data_issue_search,
            get_maturity_overview,
            list_maturity_records,
            explain_maturity_record,
            get_maturity_responsibility_context,
        ]
    )
