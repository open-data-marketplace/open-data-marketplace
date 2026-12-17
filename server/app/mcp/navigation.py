"""Bounded quality and issue reads through Marketplace's existing checked policies."""

import json
from datetime import UTC, datetime
from typing import Literal, TypedDict

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.agent_scope import agent_asset_scope, scoped_agent_session
from app.authorization.principal import AgentPrincipal, Principal
from app.data_issues import service as issues
from app.data_issues.schemas import (
    IssueDetail,
    IssueListItem,
    IssueStatus,
    Severity,
    SubjectType,
)
from app.data_quality import scoring
from app.data_quality import service as quality
from app.data_quality.check_ownership import AGENT_CHECK_PROVIDER, agent_check_instance
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityCheckRead, DataQualityResultRead
from app.external_agents.service import current_agent
from app.users.model import User

NAVIGATION_TOOLS = frozenset(
    {
        "data_quality_list_checks",
        "data_quality_get_asset",
        "data_quality_get_check_history",
        "data_issue_search",
        "data_issue_get",
        "data_issue_find_similar",
    }
)


class NavigationError(BaseModel):
    """Shared MCP error payload; retain the historical model name for existing callers."""

    code: Literal[
        "authentication_required",
        "not_found_or_forbidden",
        "domain_contribution_disabled",
        "invalid_input",
        "changed",
        "expired",
        "timeout",
        "unavailable",
        "published_product_asset_removal_forbidden",
        "mutation_committed",
    ]
    message: str
    retryable: bool = False
    correlation_id: str | None = None


def safe_error(status: int, correlation_id: str | None = None) -> NavigationError:
    # Public denial must conceal whether a protected issue, Asset or source reference exists.
    if status == 401:
        return NavigationError(
            code="authentication_required",
            message="Authentication is required to use Marketplace discovery.",
        )
    if status in (403, 404):
        return NavigationError(
            code="not_found_or_forbidden",
            message="The requested entity was not found or is not visible.",
        )
    if status in (400, 422):
        return NavigationError(
            code="invalid_input", message="The navigation request is invalid."
        )
    if status == 409:
        return NavigationError(
            code="changed",
            message="Marketplace metadata changed; refresh this investigation.",
        )
    if status == 410:
        return NavigationError(
            code="expired", message="Evidence expired; refresh this investigation."
        )
    if status in (408, 504):
        return NavigationError(
            code="timeout",
            message="Navigation timed out.",
            retryable=True,
            correlation_id=correlation_id,
        )
    return NavigationError(
        code="unavailable",
        message="Marketplace navigation is unavailable.",
        retryable=status >= 500 or status == 429,
        correlation_id=correlation_id,
    )


class PageInput(BaseModel):
    """All navigation collections have an explicit bounded continuation window."""

    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class QualityChecksInput(PageInput):
    """Asset identities originate from Product detail or explicit Term mappings."""

    data_asset_id: int = Field(gt=0)
    latest_outcome: Literal["pass", "warn", "fail", "error", "not_evaluated"] | None = (
        None
    )


class QualityHistoryInput(PageInput):
    """One check's history avoids expanding other Assets in a shared execution."""

    data_quality_check_id: int = Field(gt=0)


class IssueSearchInput(PageInput):
    """Only filters implemented by the checked issue service are accepted."""

    query: str = Field(default="", max_length=255)
    data_domain_id: int | None = Field(default=None, gt=0)
    severity: Severity | None = None
    status: IssueStatus | None = None
    subject_type: SubjectType | None = None
    subject_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_subject_type(self) -> "IssueSearchInput":
        # An untyped number must never silently broaden a relationship search.
        if self.subject_id is not None and self.subject_type is None:
            raise ValueError("subject_type is required")
        return self


class IssueGetInput(PageInput):
    """Offset and limit apply to linked subjects, not issue identity."""

    data_issue_id: int = Field(gt=0)


class ResourceReference(BaseModel):
    """A source identity supports re-reading; it is neither a receipt nor an access grant."""

    entity_type: (
        Literal[
            "data_asset",
            "data_quality_check",
            "data_quality_result",
            "data_quality_execution",
            "data_issue",
            "critical_data_element",
        ]
        | SubjectType
    )
    entity_id: int
    source_reference: str


class NavigationEvidence(BaseModel):
    """Standalone observations preserve provenance without creating browser conversations."""

    source_tool: str
    arguments: dict[str, JsonValue]
    observed_at: datetime
    references: list[ResourceReference]
    authorization_scope: Literal["current_caller"] = "current_caller"
    disclosure_policy: Literal["reauthorize_on_read"] = "reauthorize_on_read"
    durable_receipt: Literal[False] = False
    database_timestamp_timezone: Literal["UTC"] = "UTC"


class NavigationPage(BaseModel):
    """Completeness describes the current authorized population and page."""

    total: int
    offset: int
    limit: int
    has_more: bool
    next_offset: int | None
    complete: bool = Field(
        description="This response covers the entire authorized collection, not a historical snapshot; inspect omitted_fields for payload omissions."
    )
    content_complete: bool = Field(
        default=True,
        description="False when oversize provider fields were omitted or issue text was truncated.",
    )
    evidence: NavigationEvidence
    omitted_fields: list[str] = Field(default_factory=list)


class QualityChecksPage(NavigationPage):
    items: list[DataQualityCheckRead]


class ExecutionContext(BaseModel):
    """Execution metadata contains no sibling results or internal error diagnostics."""

    id: int
    execution_status: str
    started_at: datetime
    completed_at: datetime | None


class QualityHistoryPage(NavigationPage):
    check: DataQualityCheckRead
    items: list[DataQualityResultRead]
    executions: list[ExecutionContext]


class IssueSummary(BaseModel):
    """Compact issue facts exclude action suggestions and unrelated participant details."""

    id: int
    reference: str
    title: str
    status: IssueStatus
    severity: Severity
    data_domain_id: int
    version: int
    updated_at: datetime


class IssueSearchPage(NavigationPage):
    items: list[IssueSummary]


class IssueSubject(ResourceReference):
    """Subject types retain the issue service's vocabulary, including asset."""

    entity_type: SubjectType
    name: str
    role: str


class IssueDetailPage(NavigationPage):
    issue: IssueSummary
    description: str
    business_impact: str | None
    root_cause: str | None
    resolution_summary: str | None
    subjects: list[IssueSubject]


def reference(kind: str, identity: int) -> ResourceReference:
    # Preserve real source keys rather than manufacturing durable evidence tokens.
    return ResourceReference.model_validate(
        dict(
            entity_type=kind, entity_id=identity, source_reference=f"{kind}:{identity}"
        )
    )


class PageMetadata(TypedDict):
    """One envelope is shared by each typed navigation page."""

    total: int
    offset: int
    limit: int
    has_more: bool
    next_offset: int | None
    complete: bool
    evidence: NavigationEvidence


def _page(
    tool: str, data: PageInput, total: int, returned: int, refs: list[ResourceReference]
) -> PageMetadata:
    # Offset continuation repeats this tool with the same scope and filters.
    more = data.offset + returned < total
    if returned > data.limit or more and returned == 0:
        # Do not emit a continuation that repeats the same empty page indefinitely.
        raise HTTPException(409, "Navigation collection changed; refresh the request")
    return PageMetadata(
        total=total,
        offset=data.offset,
        limit=data.limit,
        has_more=more,
        next_offset=data.offset + returned if more else None,
        complete=data.offset == 0 and not more,
        evidence=NavigationEvidence(
            source_tool=tool,
            arguments=data.model_dump(mode="json"),
            observed_at=datetime.now(UTC),
            references=refs,
        ),
    )


def _asset(db: Session, actor: Principal, identity: int) -> None:
    # The authenticated runtime applies the established Agent Asset scope to this lookup.
    # Query explicitly rather than relying on a potentially cached identity-map object.
    if isinstance(actor, User) and actor.is_disabled:
        raise HTTPException(403, "Reader unavailable")
    if isinstance(actor, AgentPrincipal):
        # Check membership in SQL even when called outside the MCP session wrapper.
        scope = agent_asset_scope(actor.domain_id)
        statement = select(scope.c.asset_id).where(scope.c.asset_id == identity)
    else:
        statement = select(Asset.id).where(Asset.id == identity)
    if db.scalar(statement) is None:
        raise HTTPException(404, "Asset not found")


def _bounded(model: BaseModel, omitted: list[str], path: str) -> dict:
    # Large provider JSON/text is omitted explicitly, never replaced by an invented value.
    values = model.model_dump()
    for key, value in values.items():
        if (
            isinstance(value, str)
            and len(value) > 12000
            or isinstance(value, (dict, list))
            and len(json.dumps(value, default=str)) > 12000
        ):
            values[key] = None
            omitted.append(f"{path}.{key}")
    return values


def _check(db: Session, actor: Principal, identity: int) -> DataQualityCheckRead:
    # An agent-owned receipt can reach a Check on an unlinked Asset through the exact-domain policy.
    if isinstance(actor, AgentPrincipal):
        check_key = db.execute(
            select(
                DataQualityCheck.asset_id,
                DataQualityCheck.provider,
                DataQualityCheck.external_instance,
            ).where(DataQualityCheck.id == identity)
        ).one_or_none()
        if check_key is None:
            raise HTTPException(404, "Data Quality check not found")
        if (
            check_key.provider == AGENT_CHECK_PROVIDER
            and check_key.external_instance == agent_check_instance(actor.agent_id)
        ):
            fresh = current_agent(db, actor, {"data_quality_get_check_history"})
            check = quality.read_check(db, identity, owner=fresh)
        else:
            # Other Checks retain the established Product-membership catalogue boundary.
            with scoped_agent_session(db, actor):
                _asset(db, actor, check_key.asset_id)
                check = quality.read_check(db, identity)
    else:
        check = quality.read_check(db, identity)
        _asset(db, actor, check.asset_id)
    outcome = db.scalar(
        select(scoring.check_outcome_expression(datetime.now(UTC).replace(tzinfo=None)))
        .select_from(DataQualityCheck)
        .outerjoin(
            DataQualityResult, DataQualityResult.current_check_id == DataQualityCheck.id
        )
        .outerjoin(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .where(DataQualityCheck.id == identity)
    )
    return check.model_copy(update={"current_outcome": outcome})


def list_checks(
    db: Session, actor: Principal, data: QualityChecksInput
) -> QualityChecksPage:
    # Asset scoping precedes the domain service's count, outcome filtering and stable paging.
    _asset(db, actor, data.data_asset_id)
    page = quality.list_checks(
        db,
        asset_id=data.data_asset_id,
        latest_outcome=data.latest_outcome,
        offset=data.offset,
        limit=data.limit,
    )
    omitted: list[str] = []
    items = [
        DataQualityCheckRead.model_validate(_bounded(row, omitted, f"items[{i}]"))
        for i, row in enumerate(page.items)
    ]
    refs = [reference("data_asset", data.data_asset_id)] + [
        reference("data_quality_check", row.id) for row in items
    ]
    for row in items:
        if row.latest_result:
            refs.extend(
                [
                    reference("data_quality_result", row.latest_result.id),
                    reference("data_quality_execution", row.latest_result.execution_id),
                ]
            )
    return QualityChecksPage(
        **_page("data_quality_list_checks", data, page.total, len(items), refs),
        items=items,
        omitted_fields=omitted,
        content_complete=not omitted,
    )


def check_history(
    db: Session, actor: Principal, data: QualityHistoryInput
) -> QualityHistoryPage:
    # Only the selected check's result page is materialized, including archived history.
    check = _check(db, actor, data.data_quality_check_id)
    results, total = quality.list_check_results(
        db, check.id, offset=data.offset, limit=data.limit
    )
    execution_ids = {row.execution_id for row in results}
    executions = (
        list(
            db.execute(
                select(
                    DataQualityExecution.id,
                    DataQualityExecution.execution_status,
                    DataQualityExecution.started_at,
                    DataQualityExecution.completed_at,
                )
                .where(DataQualityExecution.id.in_(execution_ids))
                .order_by(DataQualityExecution.id)
            )
        )
        if execution_ids
        else []
    )
    omitted: list[str] = []
    items = [
        DataQualityResultRead.model_validate(_bounded(row, omitted, f"items[{i}]"))
        for i, row in enumerate(results)
    ]
    check_values = _bounded(check, omitted, "check")
    refs = [
        reference("data_asset", check.asset_id),
        reference("data_quality_check", check.id),
    ]
    refs += [reference("data_quality_result", row.id) for row in items]
    refs += [
        reference("data_quality_execution", identity)
        for identity in sorted(execution_ids)
    ]
    return QualityHistoryPage(
        **_page("data_quality_get_check_history", data, total, len(items), refs),
        check=DataQualityCheckRead.model_validate(check_values),
        items=items,
        executions=[ExecutionContext(**row._mapping) for row in executions],
        omitted_fields=omitted,
        content_complete=not omitted,
    )


def _human(actor: Principal) -> User:
    # Issue policy uses real User participation; agents must never borrow their issuer's identity.
    if isinstance(actor, AgentPrincipal) or actor.is_disabled:
        raise HTTPException(403, "Issue reader unavailable")
    return actor


def _issue_summary(row: IssueListItem | IssueDetail) -> IssueSummary:
    # Keep the original issue identity, lifecycle and version for subsequent checked reads.
    return IssueSummary.model_validate(
        dict(
            id=row.id,
            reference=row.reference,
            title=row.title,
            status=row.status,
            severity=row.severity,
            data_domain_id=row.data_domain.id,
            version=row.version,
            updated_at=row.updated_at,
        )
    )


def search_issues(
    db: Session, actor: Principal, data: IssueSearchInput
) -> IssueSearchPage:
    # Checked issue visibility runs before both count and newest/ID pagination.
    user = _human(actor)
    filters = issues.IssueFilters(
        search=data.query or None,
        data_domain_id=data.data_domain_id,
        severity=data.severity,
        status=data.status,
        subject_type=data.subject_type,
        subject_id=data.subject_id,
    )
    page = issues.list_issues(db, user, filters, data.offset, data.limit, "newest")
    # Recheck each returned identity to fail closed if participant/privacy policy changed.
    items = [_issue_summary(issues.read_issue(db, user, row.id)) for row in page.items]
    return IssueSearchPage(
        **_page(
            "data_issue_search",
            data,
            page.total,
            len(items),
            [reference("data_issue", row.id) for row in items],
        ),
        items=items,
    )


def get_issue(db: Session, actor: Principal, data: IssueGetInput) -> IssueDetailPage:
    # Reuse the same authoritative issue policy as receipt reauthorization and native tools.
    row = issues.read_issue(db, _human(actor), data.data_issue_id)
    subjects = sorted(row.subjects, key=lambda subject: subject.id)[
        data.offset : data.offset + data.limit
    ]
    linked = [
        IssueSubject(
            **reference(s.subject_type, s.subject_id).model_dump(),
            name=s.name,
            role=s.role,
        )
        for s in subjects
    ]
    omitted: list[str] = []
    fields = {
        name: getattr(row, name)
        for name in (
            "description",
            "business_impact",
            "root_cause",
            "resolution_summary",
        )
    }
    for name, value in fields.items():
        if value and len(value) > 12000:
            fields[name] = value[:12000]
            omitted.append(name)
    return IssueDetailPage(
        **_page(
            "data_issue_get",
            data,
            len(row.subjects),
            len(linked),
            [reference("data_issue", row.id), *linked],
        ),
        issue=_issue_summary(row),
        subjects=linked,
        omitted_fields=omitted,
        content_complete=not omitted,
        **fields,
    )
