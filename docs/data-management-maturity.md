# Data Management Maturity

[Documentation index](README.md) · [Project overview](../README.md)

The [shared metric catalogue](#shared-metric-catalogue) describes the three versioned Domain indicators used by the dashboard and assistant. See [KPI definitions](#kpi-definitions) for the governance dashboard measures.

The Data Management Maturity API provides live, authorized read-only completeness
and governance measurements. It is not a historical report or a single overall
maturity score. The API has no cache; every overview and drill-down is evaluated
from current database state.

The overview uses the standard full-width landing hero, integrated overlay
breadcrumb and 64px soft leading icon. Original text-free artwork depicts
connected analytical steps; the maturity chart icon reuses the shared indigo
theme. The artwork is decorative, not a composite maturity score. Domain filters,
refresh and Ask AI remain available in the header without changing metric or
authorization semantics.

## Shared metric catalogue

The signed-in `GET /data-management-maturity/metric-catalogue` endpoint
returns the definitions, domain attribution, lifecycle filters, deduplication
rules and limitations. The [versioned server definitions](../server/app/data_management_maturity/metric_catalogue.py)
are the source of truth.

| Metric | What qualifies |
| --- | --- |
| Data Product reuse | A published Product has direct associations with at least two distinct active Use Cases. Contracts and runtime usage are separate evidence. |
| CDEs with configured quality coverage | An approved CDE has an explicit mapping to a non-archived Asset with an active direct check. An unmapped CDE cannot establish coverage. |
| Active Use Cases missing recorded Business Value | An active Use Case has no structurally valid, informative qualitative or quantitative Business Value. |

## KPI definitions

Definition versions describe measurement semantics. The first release assigns
`1.0.0` to each definition.

| Key | Version | Eligible population | Numerator |
|---|---|---|---|
| `use_cases_without_meaningful_business_value` | `1.0.0` | Active Use Cases | No linked Business Value meets the completeness policy below. |
| `data_products_without_consuming_use_cases` | `1.0.0` | Published Data Products | No current qualifying Data Use Contract covers an active Use Case. |
| `data_assets_without_description` | `1.0.0` | Active, deprecated or missing Assets; archived Assets are excluded | Stored description is null, empty or POSIX-whitespace-only. |
| `data_assets_without_effective_data_owner` | `1.0.0` | Active, deprecated or missing Assets; archived Assets are excluded | No owner assignment exists, or nearest inherited assignments conflict. |
| `data_products_without_business_terms` | `1.0.0` | Published Data Products | No effective direct Product–Term link exists. |
| `approved_cdes` | `1.0.0` | Proposed or approved CDE designations on current, non-archived Terms | Designation status is approved. |

`GET /data-management-maturity/kpis` returns these same structured definition
objects embedded in the overview, including the label, description, entity type,
gap/progress classification, desired direction, numerator and denominator
explanations, attribution, caveats and drill-down support.

### Meaningful Business Values

A Business Value must have the persisted required metadata, a valid qualitative
or quantitative measurement shape, and a valid one-off or recurring period. Its
name or description must contain informative text. Blank and whitespace-only
text, and exact case-insensitive trimmed values `tbd`, `todo`, `n/a`, `na`,
`unknown` and `-`, are not informative. The generic migrated name
“Expected business value” is not informative by itself, though an informative
description is sufficient. Quantitative benefits additionally require a
nonnegative estimate and informative unit; zero is valid. Qualitative benefits
do not need a numeric estimate. Optional description text is not required when
the name is informative.

This deterministic completeness policy does not verify that a claimed benefit
will be achieved. It does not annualize values, compare monetary thresholds,
convert currencies or use semantic model evaluation. Manual and saved
AI-generated Business Values follow the same policy.

### Contractual Product coverage

Coverage follows the approved Data Product association through its Data Use
Contract to an active Use Case. The association must be approved; the contract
must be approved or implemented and effective on the evaluation's UTC calendar
date. Start and end dates are inclusive. Future and expired contracts do not
count. A rejected contract does not count even if an individual Product
association looks approved. The independent Data Product–Use Case discovery
association is not contractual coverage. This KPI measures contracts, not
observed runtime consumption; a Use Case can be in a different Data Domain from
the Product.

### Effective ownership

The existing Asset ownership rules are preserved: a direct assignment wins;
otherwise the nearest level of incoming `contains` ancestors is considered.
Multiple assignments at that level that agree on one User resolve to that
owner; different Users are a conflict and count as a gap. Ancestor status and
relationship metadata do not remove a path, and cycles terminate. Disabled
assigned Users remain recorded owners but cannot satisfy effective ownership. A
disabled direct assignment prevents fallback; different nearest assigned Users
remain a conflict even when one is disabled. Missing referenced Users or owner
timestamps are integrity failures: the evaluation is logged and fails safely rather than
returning partial counts. No ownership fallback through Source Systems,
Domains, stewards, custodians or Products is used.

The batch query uses a cycle-safe recursive CTE. It stops walking each path at
its first assigned Asset and deduplicates assignments at the nearest depth.
Complex, highly branching unassigned graphs can still expand many simple paths;
MySQL's configured recursion limit fails the evaluation instead of silently
truncating it. Validate query plans and graph size in the target deployment
before materially increasing lineage density.

## Attribution and scope

Counts are attributed once, directly, without rolling children into parent
rows:

* Use Cases use `UseCase.domain_id`.
* Data Products use `DataProduct.domain_id`.
* CDEs use `CriticalDataElement.data_domain_id`; a null value is enterprise
  shared.
* Assets use `SourceSystem.data_domain_id`. An Asset with no Source System is
  `unassigned`; an Asset whose Source System has no Data Domain is
  `enterprise_shared`.

All existing Data Domains in scope are returned, including zero-count Domains.
`domain_scope=descendants` expands selected Domain IDs and returns each resolved
Domain separately. A summary is the sum of its returned disjoint Domain and
special-bucket rows. With an explicit Domain filter, special buckets default to
excluded; without one, both default to included. Set
`include_enterprise_shared` or `include_unassigned` explicitly to override those
defaults. A filtered summary is the total within that applied scope.

Each metric reports `numerator`, `denominator`, `percentage` and
`percentage_status`. Percentage is `100 × numerator / denominator`, calculated
with Decimal and rounded half-up to one decimal place. A zero denominator has
counts `0/0`, a null percentage and `not_applicable` status. Summary
percentages are calculated from summary counts, never averages of row
percentages.

## Access and evaluation

Maturity access is granted to enabled administrators and users whose platform
role is explicitly set to `central_data_steward`. An agent principal also needs
the explicit `data_management_maturity:read` token permission. An administrator
can assign or revoke the central role through the existing user-management
update workflow; it is never seeded or inferred from a domain Data Steward
assignment. Ordinary readers, domain stewards and public catalogue visitors
receive no maturity access automatically. Disabled users and revoked or
expired agent credentials remain denied. The central role and token permission
are read-only and do not grant private glossary/catalogue access, edits,
approvals or platform administration.

The central role requires the small MySQL `users.role` enum migration because
the existing platform role could not represent a central assignment. Downgrade
revokes the role by returning assigned central users to `guest`; no automatic
assignment or account seeding is performed.

The central reader is trusted with the enterprise management dataset and
bounded relationship evidence needed to evaluate these KPIs, including
cross-domain contractual consumers. That privilege is limited to the maturity
services and does not change ordinary catalogue authorization. The policy is
checked in HTTP dependencies and again in each service entry point. Responses
use `Cache-Control: no-store` on canonical and `/api` routes.

The navbar's **More → Administration → Data management maturity** entry and
the section directory are available to signed-in administrators in both public
and private catalogue deployments. The page checks the maturity read capability;
public catalogue mode alone never grants access. Domain-scoped access for Lead
Data Stewards and Data Domain owners is not enabled by this navigation change.

The overview establishes a request-local MySQL `REPEATABLE READ` transaction
before authentication's first database read. Its measurement queries therefore
share one InnoDB consistent-read snapshot. The response includes UTC evaluation
timestamps and the effective contract date. A later drill-down starts a fresh
evaluation and may legitimately reflect changes since the overview.
Explanations and context capture their own repeatable-read snapshot and one UTC
effective contract date.

## Endpoints

### Overview

```http
GET /data-management-maturity/overview
GET /api/data-management-maturity/overview?domain_ids=12&domain_scope=descendants&kpi_keys=approved_cdes
```

Filters:

* Repeat positive `domain_ids` to select Domains.
* `domain_scope=direct|descendants` (default `direct`).
* Repeat `kpi_keys` to select one or more stable keys (default all six).
* `include_enterprise_shared` and `include_unassigned` are optional booleans.
* Unknown query parameters, invalid IDs or KPI keys, and empty selections are
  rejected. Missing requested Domains return 404.

Representative response (counts are illustrative):

```json
{
  "definitions": [
    {
      "key": "approved_cdes",
      "definition_version": "1.0.0",
      "label": "Approved Critical Data Elements",
      "description": "Measures approved CDE designations on current, non-archived Business Terms.",
      "entity_type": "critical_data_element",
      "classification": "progress",
      "desired_direction": "higher_is_better",
      "numerator_explanation": "Eligible CDE designation records with APPROVED status.",
      "denominator_explanation": "Readable CDE designations in PROPOSED or APPROVED status whose Term is current and not archived.",
      "domain_attribution": "Directly attributed by CDE.data_domain_id; null domain means enterprise shared.",
      "caveats": [
        "Counts designation IDs rather than distinct Business Terms.",
        "Draft Terms can have eligible approved designations; CDE approval is an independent lifecycle."
      ],
      "drilldown_supported": true
    }
  ],
  "summary": [
    {
      "kpi_key": "approved_cdes",
      "definition_version": "1.0.0",
      "numerator": 8,
      "denominator": 10,
      "percentage": 80.0,
      "percentage_status": "available"
    }
  ],
  "rows": [
    {
      "attribution": {
        "kind": "domain",
        "domain_id": 12,
        "domain_name": "Customer",
        "parent_domain_id": null,
        "parent_domain_name": null
      },
      "metrics": [
        {
          "kpi_key": "approved_cdes",
          "definition_version": "1.0.0",
          "numerator": 6,
          "denominator": 7,
          "percentage": 85.7,
          "percentage_status": "available"
        }
      ]
    },
    {
      "attribution": {"kind": "enterprise_shared"},
      "metrics": [
        {
          "kpi_key": "approved_cdes",
          "definition_version": "1.0.0",
          "numerator": 2,
          "denominator": 3,
          "percentage": 66.7,
          "percentage_status": "available"
        }
      ]
    }
  ],
  "filters": {
    "requested_domain_ids": [12],
    "domain_scope": "direct",
    "resolved_domain_ids": [12],
    "include_enterprise_shared": true,
    "include_unassigned": false,
    "kpi_keys": ["approved_cdes"]
  },
  "evaluation": {
    "mode": "current_live",
    "evaluation_started_at": "2026-10-27T14:00:00Z",
    "evaluation_completed_at": "2026-10-27T14:00:01Z",
    "effective_contract_date": "2026-10-27",
    "effective_contract_timezone": "UTC",
    "snapshot_isolation": "REPEATABLE READ",
    "drilldown_is_fresh_evaluation": true
  }
}
```

### KPI definitions

```http
GET /data-management-maturity/kpis
```

Returns the definition registry without running measurement queries.

### KPI records

```http
GET /data-management-maturity/kpis/data_assets_without_effective_data_owner/records?population=numerator&page=1&page_size=25
GET /api/data-management-maturity/kpis/approved_cdes/records?population=denominator&bucket=enterprise_shared
```

`population=numerator` returns records matching the KPI numerator and their
reason codes. `population=denominator` returns all eligible records and a
`matches_numerator` flag; compliant records have no gap reason. The optional
`domain_id` or `bucket=enterprise_shared|unassigned` narrows the resolved
summary scope; they are mutually exclusive. Pagination is bounded to 100,
ordered by display name and then entity ID, and the response includes fresh
metric counts, total matching records, applied scope and evaluation metadata.
Record summaries deliberately omit Business Value narratives, contract
contents, user directories and unrelated private metadata.

## Adding a KPI

1. Add a stable key, semantic version, definition text and attribution rules to
   the explicit registry in `server/app/data_management_maturity/definitions.py`.
2. Add its eligibility, attribution and numerator predicate to the shared query
   builders in `server/app/data_management_maturity/queries.py`. Keep overview
   aggregation and record projection on the same predicates.
3. Wire the evaluator into the family aggregate and normalized record query in
   `server/app/data_management_maturity/service.py` and `queries.py`.
4. Add focused tests for the SQL predicate, domain/special-bucket additivity,
   authorization and overview/drill-down agreement. Add MySQL integration
   coverage for MySQL-specific behavior.
5. Document the measurement semantics and increment the definition version
   whenever eligibility, attribution or numerator meaning changes.

The API intentionally has no generic formula engine, persisted KPI model,
historical period, cache, worker or scheduled job.

## Record explanations

```http
GET /data-management-maturity/kpis/data_products_without_consuming_use_cases/records/42/explanation?offset=0&limit=25
GET /api/data-management-maturity/kpis/approved_cdes/records/18/explanation
```

The endpoint accepts only the entity type fixed by the selected KPI. A
nonexistent record uses safe 404 behavior; a readable but ineligible record
returns `eligible: false` with explicit exclusion reasons. Both numerator gaps
and eligible compliant records are explained. The response includes the
versioned definition, entity summary and canonical link, enterprise
authorization and direct attribution scope, evaluation timestamp and UTC
contract date, eligibility and numerator outcome, stable reason codes,
structured evidence, caveats, and evidence pagination. `offset` defaults to 0
and `limit` to 25 (maximum 100). A page that does not contain all related
evidence sets `evidence_pagination.complete` to false; evaluation uses the
full shared predicates and is never based on only the returned evidence page.

Stable reason-code families include:

| KPI | Examples |
|---|---|
| Business Value | `no_business_values`, `no_meaningful_business_values`, `satisfies_kpi`, `not_eligible_use_case_not_active` |
| Contractual consumption | `no_current_contracted_consumer`, `has_current_contracted_consumers`, `product_association_not_approved`, `contract_not_approved_or_implemented`, `contract_not_yet_effective`, `contract_expired`, `use_case_not_active` |
| Description | `description_missing`, `description_presence_only`, `description_blank`, `description_present`, `asset_archived` |
| Effective ownership | `no_effective_data_owner`, `effective_owner_resolved`, `no_owner_assignment`, `conflicting_nearest_assignments`, `asset_archived` |
| Business Terms | `no_effective_business_term`, `effective_direct_business_term`, `association_not_published`, `term_not_current`, `term_archived`, `term_not_published` |
| CDEs | `designation_approved`, `designation_not_approved_or_term_ineligible`, `cde_designation_status_ineligible`, `approval_is_not_publication` |

Reason codes are stable API values; messages are explanatory display text.
Business Value evidence reports structural completeness, informative text,
measurement shape, and recurrence checks without returning its full narrative
or claiming financial verification. Contract evidence includes association
and contract identifiers, status and dates, approval, consuming Use Case
status and domain, and qualification reasons. Discovery-only Product–Use Case
links are reported separately and never count as contractual coverage. Direct
Business Term associations report pending retirement; an already published
link remains effective until publication retires it. CDE evidence separates
designation approval from Business Term publication.

## Bounded governance context

```http
GET /data-management-maturity/entities/data_product/42/context
GET /api/data-management-maturity/entities/data_product/42/context?sections=data_use_contracts&sections=business_terms&limit=50
```

Supported entity types are `use_case`, `data_product`, `data_asset`, and
`critical_data_element`. The default response is a compact identity,
attribution and evaluation summary with no relationship collections. Repeated
`sections` explicitly select only supported governance sections:

* Use Case: `business_values`, `data_use_contracts`.
* Data Product: `data_use_contracts`, `consuming_use_cases`, `business_terms`,
  `assets`, `discovery_use_cases`.
* Data Asset: `source_system`, `attribution`, `ownership`, `containment`.
* CDE: `business_terms`, `designation`, `approval`.

An incompatible or unknown section is rejected. Each selected section is
independently paged with `offset` (default 0) and `limit` (default 25, maximum
100). Responses contain relationship summaries only: no source credentials,
connection configuration, full user directory, unrelated content, or
unrestricted graph traversal. `consuming_use_cases` are contract-backed;
`discovery_use_cases` are noncontractual associations and never establish
coverage.

Both additions are read-only and have no mutation side effects. MCP read tools
can later call these authorization-checked services directly with the
authenticated principal; they should not call HTTP handlers internally or
repeat KPI predicates. This release adds no chat endpoint, model integration,
generic query language, intersection endpoint, cache or snapshot worker. The
APIs describe current catalogue state and contractual evidence, not observed
runtime usage or historical maturity.

## MCP tool call sequences (fixture IDs for illustration)

The Marketplace MCP server exposes these services through:
`list_maturity_indicators`, `get_maturity_overview`,
`list_maturity_records`, `explain_maturity_record`, and
`get_governance_context`.

Use fixture-style IDs below as examples only:

1. **“Compare Customer and Finance.”**
   * `list_maturity_indicators` (optional when the caller needs KPI definitions)
   * `get_maturity_overview` with `input.domain_ids=[101,202]`,
     `input.domain_scope="direct"`

2. **“Which published products have no current contracted use cases?”**
   * `list_maturity_records` with
     `input.kpi_key="data_products_without_consuming_use_cases"`,
     `input.population="numerator"`, `input.page=1`, `input.page_size=25`

3. **“Why does this product count as unused?”**
   * `explain_maturity_record` with
     `input.kpi_key="data_products_without_consuming_use_cases"`,
     `input.entity_id=42`
   * Read `explanation.evidence`, `explanation.reasons`,
     `explanation.discovery_links`, and `explanation.caveats`.

4. **“Why is this asset ownerless?”**
   * `explain_maturity_record` with
     `input.kpi_key="data_assets_without_effective_data_owner"`,
     `input.entity_id=314`
   * Read ownership-path/conflict evidence and reason codes.

5. **“Which benefits are linked to this Use Case?”**
   * `get_governance_context` with `input.entity_type="use_case"`,
     `input.entity_id=77`, `input.sections=["business_values"]`,
     `input.limit=25`

All responses include applied scope, evaluation metadata, and bounded
pagination/truncation metadata so conversational clients can request follow-up
pages without changing measurement logic.

## Overview attention status

Cards, domain rows, enterprise/shared and unassigned buckets, summary values and
CDE progress bars share a frontend-only typed policy in
`client/src/components/data_management_maturity/maturityStatus.ts`.
The five gap indicators use **Good ≤ 5%**, **Watch > 5% and ≤ 20%**, and
**Needs attention > 20%**. Approved CDEs use **Good ≥ 90%**,
**Watch ≥ 70% and < 90%**, and **Needs attention < 70%**.
Each KPI has an independently configurable entry in that centralized policy.

These are initial attention thresholds, not an overall maturity score.
They do not change measurement predicates, definition versions, eligibility,
authorization or attribution. The definitions tab and compact legend explain
the policy. Status is based on the API-provided percentage at its returned
precision, including in Counts view; percentages are not independently
recomputed or rounded. Zero gaps with eligible records are Good. Empty
populations and explicitly not-applicable percentages are neutral; missing or
invalid metrics and unknown policies are Unavailable, never Good. No progress
fill is shown for empty or unavailable populations.

Status text, icons and subtle tints reuse semantic theme tokens; entity icon
identity remains unchanged. Fixture-only browser validation lives in
`client/e2e/maturity-status.spec.mjs`, with screenshots under
`docs/design/maturity-status-*.png`. It never changes catalogue records.

## Maturity analysis API

The dashboard uses the [shared Marketplace agent](agentic-chat.md).
The separate analysis API exposes
`POST /data-management-maturity/assistant/messages` (also available under `/api`).
It is an authenticated, normal JSON request/response, not SSE. It reuses the configured
Agents SDK model from `app.state.agent_model`, provider settings, disabled
provider storage/tracing, generation admission leases, expensive-request
throttling, correlation IDs, sanitized errors and audit receipts. It does not
persist conversations or use semantic discovery, HTTP loopback or MCP transport.
No new provider or client credentials are needed.

The generated OpenAPI contracts are `MaturityAssistantRequest`,
`MaturityAssistantResponse` and `MaturityAssistantScope`. A request is:

```json
{
  "message": "Which domains need attention?",
  "conversation_id": null,
  "history": [],
  "scope": {
    "domain_ids": [101],
    "domain_scope": "direct",
    "include_enterprise_shared": false,
    "include_unassigned": false
  }
}
```

`message` is trimmed, nonempty and at most 4,000 characters. `conversation_id`
is an optional UUID used only to correlate ephemeral browser turns; it is not
an ownership or authorization grant. History contains at most ten
`{question, answer}` pairs (4,000 and 20,000 characters respectively), with a
combined history-plus-message limit of 20,000 characters. Extra fields are
rejected. Browser history is untrusted conversational context, never evidence,
identity, a role instruction or permission to change scope. The model receives
one explicitly labeled user envelope rather than forged assistant/system turns.
An ambiguous record reference should produce one concise clarification.

The response contains UUID `conversation_id` and `message_id`, `answer`,
`needs_clarification`, up to three `suggested_questions`, `blocks`,
`applied_scope` (`ResolvedFilters`), `evaluation` (`EvaluationMetadata`) and
explicit `limitations`. Blocks are a `kind`-discriminated union:

| Kind | Server-owned `data` contract |
| --- | --- |
| `definitions` | `KPIDefinition[]` |
| `overview` | `Overview` |
| `records` | `DrilldownPage` |
| `explanation` | `RecordExplanation` |
| `context` | `GovernanceContext` |
| `overlap` | `OverlapResponse` |
| `sources` | `SourcesResponse` |
| `contract_diagnostics` | `ContractDiagnosticsResponse` |
| `responsibilities` | `ResponsibilitiesResponse` |
| `briefing` | `BriefingResponse` |

The model can select only issued `evidence-N` receipts; it cannot supply block
contents, record identities or canonical links. Unknown/duplicate references,
missing evidence for a factual answer and generated URLs/record links are
rejected before delivery. Record explanation/context tools require an ID in
the current question or a record returned by a tool in the current turn.
History alone cannot supply an evidence identity. Render analytical cards from
these typed blocks and use the established entity routes, never generated prose
as a source of navigation targets.

Ten native read tools mirror the MCP operations:
`list_maturity_indicators`, `get_maturity_overview`,
`list_maturity_records`, `explain_maturity_record` and
`get_governance_context`, plus the five analytical tools documented below.
They call the same authorization-checked maturity
services, section validation, scope resolution and deterministic predicates.
No write tool, generic SQL/query tool or unrelated discovery tool is registered.
Only operational generation leases/audit receipts are written; catalogue data
and conversation history are not changed.

Only enabled browser-session administrators and explicitly assigned Central
Data Stewards pass the existing maturity service policy. An anonymous/public
catalogue visitor, ordinary Domain Steward, catalogue reader or agent bearer
credential cannot use this conversational endpoint. As with the underlying
policy, a privileged signed-in user is not made anonymous by a deployment's
public catalogue setting. The live session version, disabled state and current
capability are checked before generation, in each tool transaction and before
returning the answer. Database sessions are closed while waiting for the model.
Canonical and `/api` responses, including failures, are `no-store`.

The submitted page scope is the default, with the same direct/descendant and
special-bucket defaults as the overview. Explicit named-domain or `domain ID`
questions can override it, but a model/history-only override is rejected.
Hierarchy and bucket changes must also be explicit. One analytical scope is
used per response; the applied requested/resolved IDs, flags and evaluated KPI
keys are returned. Overview blocks retain `data.filters`; record, explanation
and context blocks retain `data.applied_scope`. Record evidence outside the
applied scope is rejected. An override is recorded in `limitations` and never
changes dashboard filters.

Limits are eight tools/evidence blocks (or the configured smaller tool limit),
five records per page, five evidence items per explanation or context section,
and at most three context sections. Pagination offsets/pages are bounded to
10,000. The configured SDK turn limit and generation deadline apply. The model
input plus cumulative whole tool-result JSON must fit the configured context
character budget; an individual tool result is accepted in full or rejected,
never character-sliced into invalid JSON or silently incomplete evidence.
Answers also use the existing configured answer budget (maximum 20,000
characters for this contract), and the complete UTF-8 response is capped at
100,000 bytes. Oversized evidence fails safely; narrow the question/scope or use
the existing paginated analytical APIs. Counts and evidence pagination remain
authoritative: never derive totals/rankings from the first five records.

Tool evaluations are independent live repeatable-read snapshots, so successive
tools or a dashboard refresh can reflect intervening catalogue changes. All
existing caveats remain: no history, composite scoring, unsupported cross-KPI
combinations outside the registered Product/Asset overlap pairs, verified financial
outcomes or observed runtime use. Explicit
unsupported requests offer a current-state alternative rather than invented
metrics. Empty populations retain null percentages/not-applicable status.
Tool failures do not produce fabricated partial answers. Safe 401/403/404/422
errors retain their status even when wrapped by the SDK; provider, timeout,
budget and invalid-output failures use a safe 503 with correlation reference.
Capacity/throttle failures use the existing 429/retry contract. Logs contain
operational IDs/counts/status only, not prompts, narratives, raw model output
or exception bodies.

Offline regression coverage lives in `tests/data_management_maturity/test_maturity_assistant.py`.
It adapts the existing `ScriptedModel` fixture to nonstreaming SDK execution and
mocks storage/provider boundaries, not the SDK tool loop. It covers typed
responses, both URL aliases, role/session renewal, scope, evidence receipts,
unsupported asks, injection-as-data, failure categories and absence of business
mutations. Ordinary tests make no live provider calls:

```bash
cd server
uv run pytest tests/data_management_maturity/test_maturity_assistant.py tests/data_management_maturity/test_data_management_maturity.py tests/mcp/test_mcp_maturity.py tests/agent/test_agent.py tests/agent/test_agent_stream_auth.py tests/core/test_rate_limiting.py -q
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

## Reusable analytical operations

The five operations in `app/data_management_maturity/advanced.py` are checked
services, shared directly by typed HTTP routes, the existing Marketplace MCP
server, and the native maturity assistant adapters. No transport loopback or
second model pipeline is involved. Every service authorizes before querying.
POST is used for complex validated read selections; none of these POSTs modifies
catalogue data, persists a briefing, allocates a task or chooses an assignee.
Canonical and `/api` route aliases are `Cache-Control: no-store`, including errors.

| Service / MCP tool | Read-only HTTP POST | Request / response |
| --- | --- | --- |
| `find_overlapping_maturity_gaps` | `/data-management-maturity/analysis/overlap` | `OverlapRequest` / `OverlapResponse` |
| `summarize_maturity_by_source_system` | `/data-management-maturity/analysis/sources` | `SourcesRequest` / `SourcesResponse` |
| `summarize_contract_coverage_gaps` | `/data-management-maturity/analysis/contract-diagnostics` | `ContractDiagnosticsRequest` / `ContractDiagnosticsResponse` |
| `get_maturity_responsibility_context` | `/data-management-maturity/analysis/responsibilities` | `ResponsibilitiesRequest` / `ResponsibilitiesResponse` |
| `prepare_domain_maturity_briefing` | `/data-management-maturity/analysis/briefing` | `BriefingRequest` / `BriefingResponse` |

These contracts live in `advanced_schemas.py`. Every response carries `request`
(the validated selection, suitable for deterministic next-page requests),
`applied_scope`, `evaluation`, versioned `definitions` and `limitations`.
Aggregate totals describe complete eligible populations, not the example page.
Paged operations carry `pagination` with exact `total`, `returned`, `has_more`
and `complete`; next pages are ordinary HTTP reads and do not require a model
call. A new page is a fresh evaluation and can reflect catalogue changes.
Each operation establishes the existing MySQL repeatable-read snapshot and
captures its UTC effective contract date once. Unexpected database failures
become safe 503 responses, never SQL or credential-bearing exception bodies.

### Overlapping gaps, not another KPI

`OverlapRequest` accepts `entity_type`, exactly two distinct compatible
`kpi_keys`, `match_mode` (`all_of` or `any_of`), the existing domain/bucket
selection, pagination, and `sort_by` (`display_name` or `id`) / `sort_order`.
The only supported pairs are:

* Products: `data_products_without_consuming_use_cases` and
  `data_products_without_business_terms`.
* Assets: `data_assets_without_description` and
  `data_assets_without_effective_data_owner`.

Unknown keys, progress indicators such as `approved_cdes`, duplicate keys and
mixed entity types are rejected. SQL combines the registered numerator predicates
before pagination; no Python/browser/agent intersection of record pages occurs.
Each entity appears once, regardless of relationship multiplicity.
`eligible_total`, `matching_total`, the count-based percentage, per-indicator
metrics and each record's `matched_kpi_keys` / `reason_codes` remain distinct.
Zero denominators retain `percentage: null` and `not_applicable`.

Example request and question:

```json
{
  "domain_ids": [1],
  "entity_type": "data_product",
  "kpi_keys": ["data_products_without_consuming_use_cases", "data_products_without_business_terms"],
  "match_mode": "all_of",
  "page_size": 5
}
```

“Which Products lack both Business Terms and contracted consumers?”

### Source System concentrations and exact drill-down

`SourcesRequest` optionally selects `source_system_ids`, or
`source_unassigned: true`, but not both. It accepts supported Asset `kpi_keys`,
the existing scope, pagination, `sort_by` (`missing_description`, `missing_owner`
or `both`), `sort_metric` (`count` or `percentage`), and `sort_order`.
Rows include the eligible Asset denominator, both registered metrics,
`both_total` / `both_percentage`, authoritative attribution and canonical Source
reference. Summary `totals` and `source_total` are independent of paginated rows.
Sorting is SQL-based with stable Source ID tie-breaking.
Only selected Asset indicators are evaluated and included in definitions/applied
KPI scope. Unselected metric fields are `null`; `both_total` / `both_percentage`
are `null` unless both indicators are selected. Description-only requests do not
run ownership traversal. Sorting by an unselected indicator, or `both` without
both selections, is rejected; an omitted sort defaults to the selected indicator.

Attribution is exclusively Asset → Source System → Data Domain. Application
Domains and Product membership are not substitutes. Existing eligibility is
preserved, including inactive Source Systems and Asset Type handling.
All matching Sources appear in the comparison; Sources with no eligible Assets
retain a zero denominator and null/not-applicable percentages. Assets lacking a Source System
appear with `source_system_id: null`, `source_unassigned: true`, no fabricated
canonical Source URL and explicit unassigned attribution. A Source without a
Data Domain remains enterprise/shared, not unassigned.

The existing KPI records HTTP/MCP/native service now accepts the same
`source_system_ids` list and `source_unassigned` flag for Asset indicators only.
They narrow the complete population **before** numerator/denominator totals and
pagination. `DrilldownPage` echoes both fields. For example:

```text
GET /data-management-maturity/kpis/data_assets_without_description/records?domain_ids=1&source_system_ids=3
```

“Which Source Systems account for most missing descriptions?”

### Non-additive contractual evidence diagnostics

The population is exactly published Products matching the existing
zero-current-contractual-consumer predicate. Approved Product association,
approved/implemented contract, inclusive start/end dates, active Use Case and
cross-domain consumer rules are unchanged. `eligible_total` is all eligible
Products; `uncovered_total` is the distinct uncovered Product total.

`categories_non_additive: true` is an explicit contract. Each category counts
distinct Products; several categories can describe one Product, so category
counts must **never** be summed to obtain the uncovered total:

| Code | Observed evidence |
| --- | --- |
| `no_contract_associations` | No contract association exists at all. |
| `future_contract` | Associated contract starts after the effective UTC date. |
| `expired_contract` | Associated contract ended before the effective UTC date. |
| `pending_product_approval` | Product association approval is pending/incomplete. |
| `rejected_evidence` | Contract or Product association approval is rejected. |
| `proposed_contract` | Contract is proposed, not yet approved. |
| `inactive_consuming_use_case` | Associated consuming Use Case is not active. |

`category` optionally selects a paginated category drill-down without changing
the full category or uncovered totals. `evidence_limit` (1–5) independently
bounds compact contract evidence per example using one batch/window query.
`evidence_total` and `evidence_truncated` disclose omitted associations. Evidence
includes statuses, effective dates, minimal consumer references and cross-domain
flags, never full contract narratives. Exclusion reasons reuse individual
explanation primitives. These are observed categories, not proven root causes;
an uncovered Product is not necessarily unused.

“Why do so many Products lack current contracted coverage?”
For a single named/identified Product, use `explain_maturity_record` instead.

### Existing accountability versus supporting responsibility

`ResponsibilitiesRequest.entities` is a distinct batch of 1–20 identified
current eligible findings, always constrained by the applied analytical scope.
It is not a people-directory search. Batched SQL resolves related domain roles,
canonical Product/Use Case ownership, CDE stewardship, Source Application
ownership, and the exact existing nearest-containing-ancestor Asset ownership
semantics. Domain responsibilities remain direct assignments in the attributed
Data Domain; they do not borrow Asset inheritance rules. Custodians cover their
assigned Application Domain and descendants, never siblings or ancestors.

Assignments disclose role, minimal `person` (`id`, `display_name`, `is_disabled`),
assignment scope, direct/inherited/related origin, source entity and whether the
role represents established accountability or supporting responsibility.
Data Custodians, Application Owners and Data Stewards are not automatically
Data Owners. Missing assignments remain missing, conflicting nearest Asset
owners remain conflicting, and disabled assigned owners still retain the
existing ownership KPI treatment.

Per finding, the displayed assignment list is bounded to 50.
`assignment_total` and `assignments_truncated` disclose the complete total;
`missing_roles` and ownership conflict status use all assignments, not the
bounded list. There are no per-record service loops or lazy user-directory loads.
The assistant requires record IDs grounded in the current question or actual
same-turn evidence, and bounds its batches further to five findings.

“Who should we involve to investigate the ownership gaps in these findings?”

### Deterministic Domain review briefing

`BriefingRequest` requires one `domain_id`, optional direct/descendant scope and
KPI selection, and `example_limit` (1–5). Enterprise/shared and unassigned
populations are never silently added. The service composes the checked overview,
relevant compatible overlaps, Source concentrations, contractual diagnostics,
bounded representative findings and responsibility context. All composed
sections share one transaction snapshot, evaluation interval and UTC effective
contract date. No model is called by this service.

Examples prioritize overlapping gaps, then uncovered Products, then remaining
selected gap populations, with stable names/IDs and distinct entity identities.
`example_selection` labels that deterministic strategy; exact aggregates remain
separate. `section_availability` identifies available, unselected and unavailable
sections. Independent optional-section safe 503 failures produce explicit
`section_errors` and a partial-briefing limitation, not invented zero counts.
Failure of the core overview fails the briefing rather than fabricating one.

Template-based `suggested_discussion_questions` are explicitly suggestions, not
agreed actions or verified financial benefits. There is no overall maturity
score, historical improvement claim, inferred causation or automatic persistence.
The assistant can concisely frame this evidence for “Prepare my review with
Finance,” resolving the explicit Domain through its authorized directory.

### Analytical grants and validation

Existing enabled administrator / explicitly assigned Central Data Steward
access remains unchanged: ordinary readers, Domain Stewards and public visitors
do not acquire this capability. MCP additionally requires both
`data_management_maturity:read`, `data_management_maturity:enterprise_read`,
and the **individual new tool grant**. Domain-restricted analytical tokens are
not broadened; cross-domain contractual evidence is not silently discarded.
Registering these tools does not add their grants to existing tokens.

The native assistant keeps the original shell/runtime, audit boundaries,
cancellation/deadline/context budgets and safe provider handling. The five
additional typed block kinds carry one analytical envelope each. Retrieved
catalogue text remains untrusted data, not instructions. Source comparisons,
contract category drill-down and overlap next pages use echoed requests rather
than another model call.
Native briefings default to one example per section so ordinary reviews fit the
existing context budget. Their model receipt explicitly omits only repeated
nested definitions/scope/evaluation/limitations already present in the root;
all findings, totals, pagination and availability remain. The full typed block
is retained unchanged for the browser. The assistant calls the briefing directly
rather than first retrieving duplicate definitions and overview evidence.

Focused offline/API/MCP tests and read-only MySQL CTE shadow fixtures:

```bash
cd server
uv run pytest tests/data_management_maturity/test_maturity_advanced.py tests/data_management_maturity/test_maturity_advanced_mysql.py tests/data_management_maturity/test_maturity_assistant.py tests/data_management_maturity/test_data_management_maturity.py tests/mcp/test_mcp_maturity.py tests/mcp/test_mcp_contract_audit.py tests/mcp/test_mcp_discovery.py tests/mcp/test_mcp_tool_visibility.py -q
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

`test_maturity_advanced_mysql.py` uses server-enforced read-only transactions and
literal CTEs shadowing the queried tables. It creates no database objects and
never resets the development application database. The existing guarded
write-fixture maturity integration suite still requires an isolated MySQL
database ending in `_test`. Ordinary assistant tests never call live providers.

The shared Marketplace agent renders structured evidence in the
embedded maturity assistant. It uses short lists and expandable sections,
not wide chat tables.
Categories are labeled non-additive, missing/conflicting assignments remain
explicit, and suggested discussion questions are not shown as agreed actions.
Person references are text, not a user-directory lookup. Links are constructed
from supported entity types and typed IDs, never returned narrative URLs.
Source counts open the existing records drawer with `drill_source_system`
(comma-separated Source System IDs) or `drill_source_unassigned=true`; those
filters remain in server requests across pagination and clear on a new dashboard
drill or filter selection.

Frontend regression and fixture-only browser verification:

```bash
cd client
npm run test -- src/components/data_management_maturity src/services/maturityAnalytics.test.ts src/services/dataManagementMaturity.test.ts
npx playwright test e2e/maturity-analytics.spec.mjs e2e/maturity-assistant.spec.mjs e2e/data-product-assistant.spec.mjs --workers=1
```

The browser journey covers all five conversations, direct deterministic
pagination/category selection, retry/loading, minimal person disclosures,
partial briefing sections, grounded Source drill-down and unchanged Data Product
assistant behavior. Synthetic fixture responses never modify catalogue records
or call a provider. Screenshots are saved under
`docs/design/maturity-analytics-*.png` at desktop, tablet and 320px widths in
light and dark themes. Long results scroll within the conversation region.

MySQL integration checks still require an isolated database ending in `_test`;
never run database-resetting suites against the running development application
or concurrently against a shared test database.

See [Data Management Maturity assistant](data-management-maturity-assistant.md)
for the shared UI, browser contract, interaction tests and visual validation
screenshots.

## Configured Data Quality coverage

The dashboard's **Governance foundations** keeps the original six KPIs. Its separate
**Data Quality coverage** section reads `GET /data-management-maturity/coverage/overview`
(or the `/api` alias) with the same domain and special-bucket filters as the governance
overview. The response carries versioned coverage definitions, summary and direct
attribution rows, resolved filters, evaluation timestamps, and the
`direct_active_check_v1` policy identifier. Both requests use the maturity reader's
administrator or explicitly assigned central-steward authorization and `no-store`
cache policy. Related aggregates run in a repeatable-read snapshot per request.

An Asset is eligible in active, deprecated, or missing status. An active
`DataQualityCheck` directly attached to that Asset establishes configured coverage.
Inactive/deprecated checks, results, score, freshness, and checks on containing
Assets do not change that fact. Distinct Asset IDs prevent multiple active checks
from multiplying counts. The supporting **Assets without active checks** metric
uses Asset attribution through its Source System's Data Domain; no Source System
means unassigned and a null Source System domain means enterprise/shared.

The three parent indicators classify distinct linked eligible Assets as fully
covered, partially covered, uncovered, or unmapped. Their numerator is partial plus
uncovered; their denominator is mapped (full plus partial plus uncovered). Unmapped
CDEs and Products are returned separately. Zero mapped records produce a null
percentage and not-applicable status. The CDE path is designation → current Term →
published Product–Term link → published Product → Product–Asset link. The base is
approved designation IDs on current, non-archived Terms, including designations on
Terms without an effective Product link. Product coverage uses published Products
and their direct Product–Asset links. Source System coverage includes inactive
systems with eligible Assets; systems with no eligible Assets are excluded.

CDEs use designation-domain attribution and Products use Product-domain
attribution. Their linked Assets may belong to any Data Domain; the selected
parent's coverage includes all linked eligible Assets. Source Systems and Asset
charts follow Source System/Asset attribution. These populations differ and their
counts must not be summed interchangeably.

`GET /coverage/{key}/records` pages the same scoped classifications as the overview;
`classification` selects one category, while `gaps_only=true` selects partial plus
uncovered records. It returns linked, covered, and uncovered eligible Asset counts
per parent. `GET /coverage/{key}/records/{parent_id}/assets` pages the linked Asset
evidence, with an optional `covered` filter. Pages are capped at 100 records and
re-evaluated live. The Vue page uses the first endpoint for cards, bars, and the
Data Quality table group, then requests drill-down pages on interaction. Its bars
show configuration categories (green full, amber partial, red none); the overall
status badge applies the existing percentage thresholds to the gap ratio.

Deterministic Playwright screenshots for desktop, tablet dark theme, 320px,
both domain column groups, and a coverage evidence dialog are in
`docs/design/coverage-evidence/`. The browser test also checks the CSS viewport
available at 200% zoom on a 1440px display and the unavailable, empty, and fully
covered response states. The screenshots are fixture evidence; they do not
represent live catalogue totals.
