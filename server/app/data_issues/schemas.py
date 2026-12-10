"""Request and response contracts for governed Data Issues."""

from datetime import date, datetime
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    model_validator,
)

Category = Literal[
    "QUALITY", "COVERAGE", "SEMANTICS", "GOVERNANCE", "PRODUCT_CONTRACT", "ACCESS"
]
IssueStatus = Literal[
    "NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION", "CLOSED"
]
ClosureOutcome = Literal[
    "REMEDIATED", "DUPLICATE", "INVALID", "WITHDRAWN", "RISK_ACCEPTED"
]
Severity = Literal["low", "medium", "high", "critical"]
QualityDimension = Literal[
    "COMPLETENESS",
    "ACCURACY",
    "CONSISTENCY",
    "VALIDITY",
    "TIMELINESS",
    "UNIQUENESS",
    "INTEGRITY",
    "AVAILABILITY",
    "OTHER",
]
NonQualityIssueType = Literal[
    "BUSINESS_TERM",
    "DATA_ASSET",
    "DATA_PRODUCT",
    "DATA_USE",
    "METADATA",
    "OWNERSHIP",
    "ACCESS",
    "OTHER",
]
SubjectRole = Literal["PRIMARY", "AFFECTED", "ROOT_CAUSE"]
SubjectType = Literal[
    "asset",
    "data_product",
    "business_term",
    "glossary",
    "data_domain",
    "application_domain",
    "source_system",
    "use_case",
    "data_use_contract",
]
ActionStatus = Literal["TODO", "IN_PROGRESS", "BLOCKED", "DONE", "CANCELLED"]
VerificationResult = Literal["PASSED", "FAILED"]
VerificationMethod = Literal[
    "DATA_QUALITY_CHECK",
    "DATA_COMPARISON",
    "MANUAL_VALIDATION",
    "BUSINESS_VALIDATION",
    "TECHNICAL_VALIDATION",
    "OTHER",
]


class SubjectWrite(BaseModel):
    """Choose one stable catalogue identity for an issue."""

    model_config = ConfigDict(extra="forbid")
    subject_type: SubjectType
    subject_id: int = Field(gt=0)
    role: SubjectRole = "AFFECTED"


class IssueIntakeFields(BaseModel):
    """A person reports a concern in a Data Domain, optionally linking subjects."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10000)
    expected_state: str | None = Field(default=None, max_length=10000)
    business_impact: str | None = Field(default=None, max_length=10000)
    category: Category | None = None
    severity: Severity = "medium"
    priority: Severity = "medium"
    suggested_assignee_id: int | None = Field(default=None, gt=0)
    evidence_url: HttpUrl | None = Field(default=None, max_length=2048)
    acceptance_criteria: str | None = Field(default=None, max_length=10000)
    target_at: AwareDatetime | None = None
    subjects: list[SubjectWrite] = Field(default_factory=list, max_length=25)


class IssueCreate(IssueIntakeFields):
    """Human and agent intake explicitly choose an accountable Data Domain."""

    data_domain_id: int = Field(gt=0)


class IssueContextRequest(BaseModel):
    """Accept notes and one existing catalogue subject for an issue draft."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    context: str = Field(min_length=1, max_length=20000)
    subject: SubjectWrite
    data_domain_id: int | None = Field(default=None, gt=0)
    category: Category | None = None


class IssueContextSuggestion(BaseModel):
    """Bound the model's proposed intake values before presenting them to a reporter."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10000)
    expected_state: str | None = Field(default=None, max_length=10000)
    business_impact: str | None = Field(default=None, max_length=10000)
    category: Category | None = None
    suggested_assignee_id: int | None = Field(default=None, gt=0)
    evidence_url: HttpUrl | None = Field(default=None, max_length=2048)


class IssueContextDraft(IssueContextSuggestion):
    """Pair a verified assignee identity with the editable generated issue fields."""

    suggested_assignee_name: str | None = None


class IssuePatch(BaseModel):
    """Only descriptive fields can be patched; workflow fields use commands."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=10000)
    expected_state: str | None = Field(default=None, max_length=10000)
    business_impact: str | None = Field(default=None, max_length=10000)
    root_cause: str | None = Field(default=None, max_length=10000)
    acceptance_criteria: str | None = Field(default=None, max_length=10000)
    resolution_summary: str | None = Field(default=None, max_length=10000)
    target_at: AwareDatetime | None = None
    suggested_assignee_id: int | None = Field(default=None, gt=0)


class Versioned(BaseModel):
    """The caller must send the issue version it reviewed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(gt=0)


class TriageCommand(Versioned):
    # Unclassified intake must be classified before it leaves triage.
    category: Category | None = None
    owner_id: int = Field(gt=0)
    acceptance_criteria: str = Field(min_length=1, max_length=10000)


class AssignCommand(Versioned):
    owner_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=2000)


class ReasonCommand(Versioned):
    reason: str = Field(min_length=1, max_length=2000)


class StartTriageCommand(Versioned):
    """Begin review without claiming ownership before the domain confirms it."""


class CompleteVerificationCommand(Versioned):
    """Record the verifier's reviewed outcome and narrative in one issue revision."""

    verification_result: VerificationResult
    verification_method: VerificationMethod
    verification_notes: str = Field(min_length=1, max_length=1000)
    verification_comments: str | None = Field(default=None, max_length=1000)
    resolution_summary: str | None = Field(default=None, max_length=10000)


class CompleteTriageCommand(Versioned):
    """Capture the reviewed concern without assigning the suggested person as owner."""

    category: Category
    quality_dimension: QualityDimension
    non_quality_issue_type: NonQualityIssueType | None = None
    related_issue_id: int | None = Field(default=None, gt=0)
    description: str = Field(min_length=1, max_length=500)
    observed_outcome: str = Field(min_length=1, max_length=500)
    expected_state: str = Field(min_length=1, max_length=500)
    business_impact: str = Field(min_length=1, max_length=500)
    severity: Severity
    data_domain_id: int = Field(gt=0)
    affected_data_domain_id: int = Field(gt=0)
    affected_subject: SubjectWrite
    suggested_assignee_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def classification_matches(self) -> "CompleteTriageCommand":
        # A non-quality concern needs its own subtype; hidden selections are not retained.
        if (self.category == "QUALITY") != (self.non_quality_issue_type is None):
            raise ValueError(
                "Choose a non-quality issue type only for a non-quality concern"
            )
        if self.affected_subject.role != "AFFECTED":
            raise ValueError("The affected subject must use the AFFECTED role")
        return self


class PlanCommand(ReasonCommand):
    """Complete triage prerequisites while agreeing the remediation plan."""

    owner_id: int | None = Field(default=None, gt=0)
    category: Category | None = None
    acceptance_criteria: str | None = Field(default=None, max_length=10000)


class PlanningActionInput(BaseModel):
    """Review new or existing remediation work as part of one complete plan."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: int | None = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=255)
    assigned_to_id: int | None = Field(default=None, gt=0)
    assigned_team_name: str | None = Field(default=None, min_length=1, max_length=255)
    target_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def single_assignee(self) -> "PlanningActionInput":
        # A team label and a named person are alternative owners of the same action.
        if self.assigned_to_id is not None and self.assigned_team_name is not None:
            raise ValueError("Choose either a person or a team for each action")
        return self


class RemediationOwnerOption(BaseModel):
    """An eligible owner is identified to AI by ID and governed role, never by name."""

    model_config = ConfigDict(extra="forbid")
    id: int = Field(gt=0)
    role: Literal["steward", "lead_data_steward", "data_domain_owner"]


class RemediationSuggestionContext(BaseModel):
    """Allow controlled classifications, role-based owner options and today's date."""

    model_config = ConfigDict(extra="forbid")
    category: Category
    quality_dimension: QualityDimension | None
    non_quality_issue_type: NonQualityIssueType | None
    subject_type: SubjectType | None
    today: date
    assignee_options: list[RemediationOwnerOption]


class RemediationActionSuggestion(BaseModel):
    """AI proposes a task, an optional eligible owner and a bounded working-day estimate."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    assigned_to_id: int | None = Field(gt=0)
    estimated_working_days: int = Field(ge=1, le=365, strict=True)


class RemediationSuggestions(BaseModel):
    """Return a small, distinct set of task and scheduling proposals for review."""

    model_config = ConfigDict(extra="forbid")
    actions: list[RemediationActionSuggestion] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def usable_actions(self) -> "RemediationSuggestions":
        # Reject unusable output rather than replacing the planner's work with a partial draft.
        if len({action.title.casefold() for action in self.actions}) != len(
            self.actions
        ):
            raise ValueError("Suggest distinct remediation actions")
        return self


class RemediationActionDraft(RemediationActionSuggestion):
    """Resolve the owner name locally and calculate the editable target outside AI."""

    assigned_to_name: str | None
    target_date: date


class RemediationSuggestionsDraft(BaseModel):
    """The reviewed form receives actionable drafts, not persisted assignments."""

    actions: list[RemediationActionDraft] = Field(min_length=2, max_length=4)


class CompletePlanningCommand(Versioned):
    """Confirm the reviewed remediation plan without splitting it across API writes."""

    remediation_approach: str = Field(min_length=1, max_length=1000)
    data_domain_id: int = Field(gt=0)
    owner_id: int = Field(gt=0)
    responsible_team_name: str | None = Field(
        default=None, min_length=1, max_length=255
    )
    priority: Severity
    target_at: AwareDatetime
    has_dependencies: bool
    dependency_description: str | None = Field(default=None, max_length=1000)
    planning_notes: str | None = Field(default=None, max_length=1000)
    actions: list[PlanningActionInput] = Field(max_length=100)
    removed_action_ids: list[int] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def distinct_actions(self) -> "CompletePlanningCommand":
        # An action cannot be updated twice or both retained and removed in one plan.
        ids = [row.id for row in self.actions if row.id is not None]
        removed = self.removed_action_ids
        if (
            len(ids) != len(set(ids))
            or len(removed) != len(set(removed))
            or set(ids) & set(removed)
            or any(identity <= 0 for identity in removed)
        ):
            raise ValueError("Choose distinct action identities to retain or remove")
        return self


class PlanningPatch(Versioned):
    """Scheduling and impact choices stay separate from narrative edits and transitions."""

    severity: Severity | None = None
    priority: Severity | None = None
    target_at: AwareDatetime | None = None


class BlockCommand(Versioned):
    reason: str = Field(min_length=1, max_length=2000)


class CloseCommand(ReasonCommand):
    outcome: Literal["DUPLICATE", "INVALID", "WITHDRAWN"]
    duplicate_of_id: int | None = Field(default=None, gt=0)


class RiskCommand(Versioned):
    rationale: str = Field(min_length=1, max_length=10000)
    review_at: AwareDatetime


class ReopenCommand(ReasonCommand):
    status: Literal["TRIAGE", "IN_PROGRESS"]


class ActionCreate(Versioned):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    assigned_to_id: int | None = Field(default=None, gt=0)
    assigned_team_name: str | None = Field(default=None, min_length=1, max_length=255)
    application_domain_id: int | None = Field(default=None, gt=0)
    target_at: AwareDatetime | None = None


class ActionPatch(Versioned):
    action_expected_version: int = Field(gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    assigned_to_id: int | None = Field(default=None, gt=0)
    assigned_team_name: str | None = Field(default=None, min_length=1, max_length=255)
    application_domain_id: int | None = Field(default=None, gt=0)
    target_at: AwareDatetime | None = None
    status: ActionStatus | None = None
    completion_summary: str | None = Field(default=None, max_length=10000)
    cancellation_reason: str | None = Field(default=None, max_length=10000)


class EvidenceCreate(Versioned):
    evidence_type: Literal["INVESTIGATION", "REMEDIATION", "VERIFICATION", "LINK"]
    explanation: str = Field(min_length=1, max_length=10000)
    action_id: int | None = Field(default=None, gt=0)
    external_url: HttpUrl | None = None
    business_term_revision_id: int | None = Field(default=None, gt=0)
    result_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_source(self) -> "EvidenceCreate":
        # A narrative alone is not verification evidence; point to a durable source.
        if self.evidence_type == "VERIFICATION" and not any(
            (self.external_url, self.business_term_revision_id, self.result_id)
        ):
            raise ValueError("Verification evidence requires a source reference")
        return self


class ExternalLinkCreate(Versioned):
    action_id: int | None = Field(default=None, gt=0)
    external_system: str = Field(min_length=1, max_length=100)
    external_identifier: str = Field(min_length=1, max_length=255)
    url: HttpUrl


class RefSummary(BaseModel):
    id: int
    name: str


class SubjectRead(BaseModel):
    id: int
    role: str
    subject_type: str
    subject_id: int
    name: str


class IssueListItem(BaseModel):
    id: int
    reference: str
    title: str
    category: str | None
    status: str
    closure_outcome: str | None
    severity: str
    priority: str
    owner: RefSummary | None
    data_domain: RefSummary
    primary_subject: SubjectRead | None
    target_at: datetime | None
    created_at: datetime
    updated_at: datetime
    blocked: bool
    overdue: bool
    version: int
    allowed_actions: list[str]


class IssueDetail(IssueListItem):
    description: str
    expected_state: str | None
    business_impact: str | None
    reporter: RefSummary | None
    suggested_assignee_id: int | None
    origin: str
    quality_last_seen_at: datetime | None = None
    recurred_from_issue: RefSummary | None = None
    root_cause: str | None
    acceptance_criteria: str | None
    resolution_summary: str | None
    blocked_reason: str | None
    verified_at: datetime | None
    closed_at: datetime | None
    resolved_at: datetime | None = None
    resolved_by: RefSummary | None = None
    duplicate_of_id: int | None
    risk_acceptance_rationale: str | None
    risk_review_at: datetime | None
    subjects: list[SubjectRead]
    observed_outcome: str | None = None
    quality_dimension: str | None = None
    non_quality_issue_type: str | None = None
    related_issue_id: int | None = None
    remediation_approach: str | None = None
    responsible_team_name: str | None = None
    has_dependencies: bool | None = None
    dependency_description: str | None = None
    planning_notes: str | None = None
    verification_result: VerificationResult | None = None
    verification_method: VerificationMethod | None = None
    verification_notes: str | None = None
    verification_comments: str | None = None


class IssuePage(BaseModel):
    items: list[IssueListItem]
    total: int
    offset: int
    limit: int


class ActionRead(BaseModel):
    id: int
    issue_id: int
    title: str
    description: str | None
    assigned_to_id: int | None
    assigned_team_name: str | None = None
    application_domain_id: int | None
    status: str
    target_at: datetime | None
    completed_at: datetime | None
    completion_summary: str | None
    cancellation_reason: str | None
    version: int


class EvidenceRead(BaseModel):
    id: int
    issue_id: int
    action_id: int | None
    evidence_type: str
    explanation: str
    submitted_by: int | None
    external_url: str | None
    business_term_revision_id: int | None
    result_id: int | None
    created_at: datetime
    attachment_filename: str | None = None
    attachment_media_type: str | None = None
    attachment_size_bytes: int | None = None


class ExternalLinkRead(BaseModel):
    id: int
    issue_id: int
    action_id: int | None
    external_system: str
    external_identifier: str
    url: str


class EventRead(BaseModel):
    id: int
    event_type: str
    previous_value: object | None
    new_value: object | None
    actor_kind: str
    actor_id: int | None
    actor_name: str | None
    occurred_at: datetime
    reason: str | None


class EventPage(BaseModel):
    items: list[EventRead]
    next_cursor: int | None


class IssueRevisionRead(BaseModel):
    id: int
    revision_number: int
    parent_revision_id: int | None
    status: str
    change_type: str
    actor_name: str | None
    reason: str | None
    created_at: datetime


class IssueFieldChange(BaseModel):
    field: str
    before: object | None
    after: object | None


class IssueRevisionComparison(BaseModel):
    older: IssueRevisionRead
    newer: IssueRevisionRead
    changes: list[IssueFieldChange]


class HistoryField(BaseModel):
    """A business-facing value, never a raw ORM or storage record."""

    field: str
    label: str
    value: str | None
    kind: Literal["text", "date", "value"] = "value"


class HistoryChange(BaseModel):
    field: str
    label: str
    before: str | None
    after: str | None
    kind: Literal["text", "date", "value"] = "value"


class IssueHistoryDetails(BaseModel):
    """An event's own immutable state and its immediate predecessor."""

    event: EventRead | None
    current_version: IssueRevisionRead | None
    previous_version: IssueRevisionRead | None
    source: str
    captured_fields: list[HistoryField]
    changes: list[HistoryChange]
    additional_information: list[str]


class LifecycleStageDetails(BaseModel):
    """A completed stage's recorded revision, or an explicit missing snapshot."""

    stage: IssueStatus
    history: IssueHistoryDetails | None


class IssueSummary(BaseModel):
    total: int
    by_status: dict[str, int]
    by_closure_outcome: dict[str, int]
    blocked: int
    overdue: int
    unassigned: int
    awaiting_verification: int


class IssueFilterOptions(BaseModel):
    """Only domains and owners represented by issues visible to this person."""

    domains: list[RefSummary]
    owners: list[RefSummary]


class IssueOptions(BaseModel):
    categories: list[str]
    statuses: list[str]
    severities: list[str]
    priorities: list[str]
    subject_types: list[str]
    can_report: bool


class IssueFilterParams(BaseModel):
    """Shared query filters for issue lists and matching summary counts."""

    status: IssueStatus | None = None
    scope: Literal["open", "closed"] | None = None
    owned_by_me: bool = False
    unassigned: bool = False
    unclassified: bool = False
    closure_outcome: ClosureOutcome | None = None
    category: Category | None = None
    severity: Severity | None = None
    priority: Severity | None = None
    owner_id: int | None = Field(default=None, gt=0)
    data_domain_id: int | None = Field(default=None, gt=0)
    reporter_id: int | None = Field(default=None, gt=0)
    assigned_to_me: bool = False
    reported_by_me: bool = False
    blocked: bool | None = None
    overdue: bool | None = None
    awaiting_verification: bool = False
    subject_type: SubjectType | None = None
    subject_id: int | None = Field(default=None, gt=0)
    subject_role: SubjectRole | None = None
    origin: Literal["MANUAL", "DQ_MONITORING", "API", "IMPORT"] | None = None
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    target_from: AwareDatetime | None = None
    target_to: AwareDatetime | None = None
    updated_from: AwareDatetime | None = None
    updated_to: AwareDatetime | None = None
    search: str | None = Field(default=None, max_length=100)


class AssignmentCandidate(BaseModel):
    id: int
    name: str
    role: str
    domain_kind: Literal["data_product", "data_domain", "application_domain"]
    contexts: list[str] = Field(default_factory=list)
    suggested: bool = False


class ActionQueuePage(BaseModel):
    items: list[ActionRead]
    total: int
    offset: int
    limit: int
