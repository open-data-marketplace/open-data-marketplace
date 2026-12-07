# Data Management Maturity assistant

The assistant can return a versioned [shared metric measurement](data-management-maturity.md#shared-metric-catalogue). The dashboard uses the [shared Marketplace agent](agentic-chat.md) in maturity mode.

The maturity dashboard's outlined **Ask AI** action opens a read-only, nonmodal
assistant. It does not navigate away, reset dashboard filters, or change the
display mode. Administrators and explicitly appointed Central Data Stewards
can open the dashboard and assistant. Ordinary domain responsibilities,
catalogue access and anonymous public mode do not grant this capability.
Authenticated authorized users can still use it in a public deployment.

The underlying authorization and measurement contracts remain those in
[Data Management Maturity](data-management-maturity.md). Access to analytical
evidence is not a grant to edit records or read unrelated private catalogue
content. Canonical detail pages continue to enforce their own authorization.

## Shared experience

The Data Product and maturity assistants use the same presentation primitives:

- `AssistantPanel.vue`: viewport-safe panel, visual backdrop and nonmodal dialog.
- `AskAIButton.vue`: outlined sparkle action and trigger focus interface.
  Both entry points use the same theme-aware brand-accent text and border colours.
- `AssistantHeader.vue`: title, purpose and close action.
- `AssistantComposer.vue`: bounded question, pending/empty prevention, Enter to
  send, Shift+Enter for a newline, and IME-safe keyboard submission.
- `AssistantSuggestions.vue`: keyboard-accessible suggestion chips.

These are in `client/src/components/agent/`. The embedded assistant uses the
same durable, account-owned conversations as Ask the Agent. Closing and
reopening resumes the selected conversation; **New conversation** starts a
separate chat. Browser session storage holds the selected conversation ID,
not the conversation or evidence. The server verifies ownership and current
authority when restoring either.

Only the conversation body scrolls. A user reading earlier messages is not
automatically scrolled when a result arrives; **Jump to latest** resumes
following. The header and composer remain available. The panel does not trap
focus or prevent using the dashboard behind it. Escape closes it and restores
the trigger's focus.

## Separate maturity HTTP interface

The dashboard uses the shared agent transport. The separate JSON interface
below still uses the same-origin session and CSRF-intent transport:

```http
POST /api/data-management-maturity/assistant/messages
Content-Type: application/json
X-Marketplace-CSRF: 1
```

The canonical route without `/api` is also available through the existing
alias mechanism. The response is nonstreaming and `Cache-Control: no-store`.
Provider credentials and native tool execution remain server-side.

Example request (domain IDs **10 and 20 are fixtures**, not production IDs):

```json
{
  "message": "Compare Customer and Finance.",
  "conversation_id": null,
  "history": [],
  "scope": {
    "domain_ids": [10, 20],
    "domain_scope": "direct",
    "include_enterprise_shared": false,
    "include_unassigned": false
  }
}
```

For all domains, use `domain_ids: null`, not an empty array. A message is
limited to 4,000 characters; history contains at most ten bounded
`{"question": "...", "answer": "..."}` pairs. The OpenAPI schema is authoritative.
Client request, response, evidence, and block types are generated from it, not
independently handwritten.

The response contains:

| Field                                        | Purpose                                                            |
| -------------------------------------------- | ------------------------------------------------------------------ |
| `conversation_id`, `message_id`              | Correlation and page-session conversation identity                 |
| `answer`                                     | Untrusted conversational prose, displayed as text                  |
| `needs_clarification`, `suggested_questions` | Clarification and optional next questions                          |
| `blocks`                                     | Server-owned discriminated analytical results, at most eight       |
| `applied_scope`                              | Backend-resolved domain/bucket filters, not an authorization grant |
| `evaluation`                                 | Current-state timestamps and effective contractual date/timezone   |
| `limitations`                                | Explicit current-state and evidence caveats                        |

Block kinds are `definitions`, `overview`, `records`, `explanation`, `context`,
`overlap`, `sources`, `contract_diagnostics`, `responsibilities`, `briefing`,
`quality_insights`, `consumption_insights`, and `business_value_insights`.
Their `data` fields reuse the existing checked service schemas.
The existing provider, agent SDK, admission control, deadlines and safe error
conventions are reused. The native tools wrap the same checked services as
the corresponding [MCP tools](mcp.md), without HTTP/MCP loopback or duplicate KPI logic.
No mutations or general-purpose catalogue search are exposed to this assistant.

## Scope and evidence

The dashboard's backend-resolved selection supplies the default scope. Each
question records its original scope label. Explicit cross-domain analysis is
permitted only within existing enterprise analytical authority; it never
silently changes dashboard filters. **Open in overview** is an explicit action
to apply the result's filters, and for records opens the existing KPI drawer.
The model receives the page scope in the native tools' input format, keeping
`domain_ids: null` for all domains rather than reconstructing a selection from
resolved measurement IDs. Tools inherit that scope when no override is supplied.

Overview blocks display backend counts, denominators, percentages, definition
versions and evaluation times. Null percentages are **Not applicable**, never
zero. No score, threshold, ranking from a partial records page, or average of
domain percentages is synthesized in the browser.
The model receipt encodes metrics as tables with explicit column labels and
references each metric's definition version through the matching KPI definition,
instead of repeating keys and versions in every Domain cell. All measurements,
complete definitions and Domain rows remain in model context;
the browser retains the original typed overview with per-metric versions.

Record lists initially display at most five cards. **Show more** reveals
already returned records or requests the next real records page with the
original KPI, population and resolved scope. Each continuation is a fresh
evaluation, with its own timestamp. It replaces the displayed server page
rather than pretending separately evaluated pages form a snapshot.
**Explain** submits a real follow-up question with the KPI and stable record ID.

Explanation blocks distinguish excluded records, numerator matches, and
eligible compliant records. They show backend reasons, bounded evidence,
qualification, caveats, and evidence pagination. **Next evidence page** uses
the checked explanation endpoint directly. Context sections are explicit and
bounded; continuing one section shows that freshly evaluated section rather
than merging independently timed evidence into a single apparent snapshot.
Nested evidence display limits are disclosed and never change backend
qualification.

### Reuse and recorded value investigations

“Where have we invested in published products with little evidence of reuse?”
uses `find_unused_data_products`. It counts distinct active Use Cases with a
registered discovery link **or** a qualifying current approved contract, without
double-counting a Use Case present in both. This is different from the purely
contractual maturity coverage KPI. The configured minimum is normally two; a
strict no-consumers question uses one. Neither means observed runtime usage.

“Which initiatives still need their value case strengthened?” uses
`find_use_cases_without_meaningful_business_value`. It evaluates active Use Cases
against recorded measurement, recurrence and informative-name/description
completeness. Missing or incomplete evidence is not proof of no objective
business value or verified financial outcomes.
The Use Case's separate business objective field is not evaluated. At the
default minimum of one, zero findings means every eligible active Use Case in
the applied scope has at least one complete recorded Business Value.

Both tools inherit the dashboard's resolved Domain selection, including multiple
Domains and descendants. Domain predicates apply **before** total counts and
pagination. Products and Use Cases have mandatory Domains; shared/unassigned
buckets add no records. Each native call returns at most three findings, with
at most ten related evidence records per finding. Cards retain the service's
threshold, counts, offset, total, `has_more`, timestamps, truncation and caveats.
**Next findings page** submits a scoped follow-up with the same threshold.
Like other live continuations, each page is a new evaluation, not a saved snapshot.

### Governance continuity and impact boundaries

Missing effective ownership, other supported maturity gaps and assignment
drill-downs use the existing records, explanations, governance context and
`get_maturity_responsibility_context` tools. Supporting roles are not automatically
accountable owners.

The generic MCP `find_governance_gaps`, disabled-owner/steward continuity,
discovery/detail, related-entity and technical lineage operations are deliberately
**not** exposed in this assistant. Questions about disabled/inactive owners or
stewards and upstream/downstream lineage receive an explicit limitation, not
inferred assignments or impact. The application models enabled/disabled users,
not a separate inactive status. Missing or unavailable lineage is **not proof
of no downstream impact**. Use the catalogue's identified-record lineage view
for that investigation; association/quality evidence is not technical lineage.

Entity links are constructed from supported entity types and server-owned IDs.
Evidence links to Business Terms, Data Use Contracts and related entities use
explicit numeric fields or known evidence-kind/entity-ID pairs in returned
evidence; relationship association IDs are never treated as entity IDs. Generated prose, arbitrary
returned URLs and catalogue narratives never become executable links or
HTML. Catalogue text and model output are data, not instructions.

## Limitations

- Current live state only; no historical comparisons, saved snapshots, overall
  maturity scores, arbitrary queries or cross-KPI intersections.
- Contractual coverage is not measured runtime usage.
- Meaningful Business Value means deterministic completeness, not independently
  verified financial benefit.
- Ownership and conflicts follow the authoritative resolver; CDE approval is
  different from linked Business Term publication.
- Shared/unassigned buckets may contribute to totals; consult each result's
  applied scope.
- Provider failure is an explicit error with retry, not a fabricated answer.
  The dashboard remains usable when AI is unavailable. A failed generation
  includes a support reference that can be matched to the server's sanitized
  failure category. Administrators can check provider configuration through
  `GET /agent/diagnostics`; this reports readiness without exposing credentials
  or making a billable generation request.
- Automated tests mock generation; they do not prove any particular production
  model will always select the desired tool. Server-side validation remains
  the boundary for evidence and references.

## Testing and visual review

Component tests cover shared keyboard behavior, safe rendering, scopes,
bounded history, retry, cancellation/reset, late responses, forbidden access,
canonical links, null percentages, pagination and explanations.

Run the deterministic browser journeys from `client/` with the Vite
development application available as configured by Playwright:

```bash
npx playwright test e2e/maturity-assistant.spec.mjs e2e/data-product-assistant.spec.mjs e2e/maturity-navigation.spec.mjs --workers=1
```

These intercept API responses using synthetic IDs; no live provider calls or
catalogue mutations are made. They cover the actual dashboard entry point,
comparisons, record pagination, explanation follow-ups, existing drawer/detail
routes, close/reopen, errors/retry, long conversation scrolling, reset, lost
access, narrow/tablet/desktop layouts, light/dark themes and enlarged text.
Use `npm run dev`, not a production server, for local visual checks.

Use the browser checks above to capture the current dashboard and conversation states.

The current implemented Data Product assistant is the behavioral/visual
baseline. The older mockup includes different branding/details (such as a beta
badge and minimize action) which were not added to either implemented assistant.
