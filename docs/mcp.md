# MCP Support and Discovery

This guide describes the Open Data Marketplace (ODM) MCP integration. The protocol server uses the current short product name `Marketplace`; server instructions present the full product identity.

Use the [tool reference](../server/app/mcp/tools/README.md) for the current tool inventory. The dated validation sections below describe earlier implementations. Capture new test output under the project’s ignored `test-results/` directory.

MCP HTTP requests share the API's configurable [request throttling](../server/README.md#api-throttling).
Usage receipts snapshot the verified caller before execution. Both MCP and native
agent tools close their business session before borrowing a connection to persist
the receipt. This releases read connections and rolls back unfinished writes on
failure, so logging never commits pending business work or requires pool overflow.
Receipt persistence failures remain visible; receipts are not silently discarded.

`data_management_search` is an independently sessioned async read: its short
authentication session verifies the human cookie or agent bearer and explicit
tool grant, then closes before keyword/vector work. Only a human ID or immutable
agent principal and a separate initiating-caller receipt snapshot leave that
session. Human authority is reloaded within the owning catalogue/retrieval
transactions; discovery visibility and final result authorization still apply.
Success, checked denials, inner failures and cancellations retain required
content-free receipts. Cancellation does not abandon receipt persistence, and
in-flight synchronous reads return their own connections when they drain.
Mutation transactions and consistent-snapshot maturity tools keep their existing
execution path; this is not a pool-size increase or a shared-session workaround.

[Marketplace guide](README.md) → [Ask the Agent](agentic-chat.md) → MCP Discovery

**Model Context Protocol (MCP)** provides a structured way for a compatible assistant or client to discover and call tools exposed by another service. In this application, the Marketplace MCP endpoint exposes authenticated catalogue discovery and a governed access-request review/submission workflow.

An external assistant can use those tools to find marketplace products, inspect a product and explore recorded business context. Explicitly authorized mutations also create Use Cases and Data Issues, post Issue comments, prepare/submit governed access requests, create unpublished Product proposals and publish immutable Product releases. MCP is an interface to existing application services. It does not create a second catalogue, grant access to business data or provide an independent approval workflow.

### Product search page reads

`data_product_search` retains catalogue search's filters, ordering and totals.
Products supplies one bounded read of the selected Product identities and their
owner and Data Domain display metadata; MCP shapes the existing response and
URLs. The read does not load Product members or owner responsibilities.
A Product or required owner becoming unavailable after selection still fails
with the existing not-found response rather than silently dropping an item.
Unavailable optional Data Domain display metadata remains null.

The PostgreSQL regression budget is at most 12 SELECTs for the search operation,
with growth of at most two between 1 and 20 results. The verified implementation
uses eight for each size, excluding authentication, transaction setup and
receipts. Independent agents also require the existing authorization scope
initialization: six additional SELECTs in a domain without Asset traversal,
making the scoped search baseline budget 14 before authentication and receipts. Asset-scope traversal may
add further authorization queries; these are unchanged and are measured
separately, not hidden in the page-read budget. Tool grants, exact-domain scope
and durable success/failure receipts remain unchanged.

## Tool error contract

Registered Marketplace tool failures use MCP `isError: true`. The error's text
content is a JSON object with the same fields across discovery, maturity, quality,
issue and mutation tools:

```json
{
  "code": "invalid_input",
  "message": "The discovery request is invalid. Check the tool's input schema.",
  "retryable": false,
  "correlation_id": null
}
```

| Code | Meaning | Retry guidance |
| --- | --- | --- |
| `authentication_required` | Current authentication is missing or invalid. | Authenticate before trying again. |
| `not_found_or_forbidden` | The requested resource is missing or unavailable to this caller. | Do not retry blindly or infer that the resource exists. |
| `invalid_input` | Arguments failed boundary or domain validation. | Correct the arguments using the advertised input schema. |
| `changed` | Metadata or a saved review conflicts with this request. | Refresh or reconcile the request; do not blindly repeat it. |
| `expired` | Referenced evidence has expired. | Obtain fresh authorized evidence. |
| `timeout` | The request timed out. | Only read tools advertise retryability. |
| `unavailable` | The request could not complete. | Inspect `retryable`; transient read failures may be retried within a bounded policy. |

`message` retains readable, sanitized guidance and may differ by tool family;
clients should branch on `code`, not parse the message. Server failures include
a server-generated `correlation_id` for support. Error responses do not echo
rejected values, protected identities, database errors or provider diagnostics.
Both missing and forbidden entity failures intentionally share a public code.

Publication validate/publish/draft failures may additionally include a bounded
`diagnostics` list of `{code, path, message}`. The top-level `invalid_input` and
`changed` codes remain unchanged. Data Products supplies only reviewed
standard-version, parser/size/complexity, ODPS/profile and revision diagnostics;
messages are fixed recovery guidance and paths use an approved field vocabulary.
Unknown or hostile locations become `/`; raw errors, rejected values and
unreviewed codes are not forwarded. `STANDARD_VERSION` identifies `/apiVersion`
and accepted `v1.1.0`. `PUBLICATION_REVISION_CONFLICT` identifies
`/expected_revision` and requires another `data_product_validate_publication`
call before publishing with the refreshed revision. Validation is still not
approval or a reservation. Missing/forbidden content stays concealed, and
`published_product_asset_removal_forbidden` and `mutation_committed` keep their
existing recovery behavior without added diagnostics.

Mutation failures always return `retryable: false`: an uncertain write requires
reconciliation and the operation's documented request-key policy, rather than
an automatic retry. This flag does not introduce any server-side retry loop.
Successful empty or partial results retain their existing schemas and are not
converted to errors. Tool names, grants, inputs and success output schemas are
unchanged. MCP handshake and other protocol outcomes remain framework-owned.
Unknown or unavailable tool names use the protocol error channel described below.

Compatibility note: older discovery/maturity errors previously contained plain
text. That readable message now lives in `message` inside the JSON text block;
MCP error signaling is preserved. Clients that parsed the old text block must
decode JSON and use the stable code. Existing newer navigation/mutation payload
fields and codes remain supported.

### Tool lookup and protocol errors

Unknown names and tools unavailable to an independently authenticated agent return
JSON-RPC `error.code: -32602`, with the same message in both cases:

```json
{
  "jsonrpc": "2.0",
  "id": 22,
  "error": { "code": -32602, "message": "Tool not found or not available." }
}
```

This follows the [MCP Tools error classification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#error-handling).
Lookup checks current bearer authority before inspecting tool arguments, so malformed
arguments cannot reveal a hidden schema. Historical aliases remain unknown names.
Input validation, resource/domain restrictions, missing workflow prerequisites and
ordinary business failures for available tools retain their sanitized `result.isError`
contracts. Invalid, expired or revoked credentials return the existing authentication
error rather than a lookup result; no browser-cookie fallback is permitted.

Lookup and discovery share the existing explicit-grant and contribution-setting policy.
Services still reauthenticate and enforce current resource/action authority at execution;
a transport session never freezes grants or credentials. Lookup adds a short independent
credential check to bearer calls, releases its transaction before execution, and does
not change the measured Product search service budget above.

Authenticated lookup denials retain content-free receipts. A registered denied tool
uses its canonical name with internal status 403; an unknown name uses the fixed label
`unknown` with status 404. The public protocol error is identical. Unknown caller-supplied
names and argument values never enter those receipts. Required receipt failures fail
closed with a sanitized, retryable `unavailable` execution result and correlation reference;
they never authorize or execute an adapter. Invalid credentials have no verified invocation
identity and do not produce an Agent invocation receipt.

The installed FastMCP middleware boundary supports explicit `MCPError` protocol responses.
Marketplace uses that public boundary, without dependency changes, installed-package
patches, private handler replacement or HTTP/SSE response rewriting. The earlier M07
lookup/error-conversion limitation is resolved. In-memory MCP clients have the same lookup
contract; direct Python `call_tool` lookup outside an MCP request retains the SDK's
`NotFoundError` and is not the consumer-facing transport.

`tests/mcp/test_protocol_dispatch.py` checks negotiated versions, lookup concealment,
registered execution/input errors, live grant and credential revocation, required receipts
and audit outages. `tests/mcp/test_external_agent_connection.py` starts the actual HTTP
application on loopback with an isolated PostgreSQL catalogue and MCP lifespan. It registers
identity, issues a credential through the administrator API and uses the standard SDK over
both handshake-era and stateless Streamable HTTP to discover and call tools, change
grants, rotate credentials and revoke access. This deterministic test needs no LLM, external provider or development data reset.

### M07 protocol acceptance

M07 closes the lookup and execution error boundary. Run the protocol acceptance
suite separately from the capability workflow tests:

```bash
cd server
DB_NAME=marketplace_test uv run --no-sync pytest \
  tests/mcp/test_protocol_dispatch.py \
  tests/mcp/test_external_agent_connection.py \
  tests/mcp/test_http_origin.py \
  tests/mcp/test_mcp_errors.py \
  tests/agent/test_agent_authority_mysql.py
```

The legacy and current HTTP clients must return equivalent public lookup errors
for unknown and hidden tools, retain structured execution errors for available
tools, and honor credential and grant changes on an existing connection. Audit
assertions check the canonical tool name and status for known denials, the fixed
label for unknown names and author attribution for successful calls. Run against
an isolated PostgreSQL test database with fixture-owned schemas.

### External Agent HTTP acceptance

Run the socket-level suite from `server/` using a disposable local PostgreSQL
database ending in `_test`. It starts the normal ODM application and registers
agents through the administrator HTTP routes. The standards-compatible SDK
clients send bearer credentials independently of the browser session. MCP uses
External Agent credentials. Application API credentials have their own caller
boundary and cannot execute MCP tools.

```bash
mkdir -p ../test-results/mcp-integration
DB_NAME=marketplace_mcp_http_test uv run --no-sync pytest \
  tests/mcp/http_contract --junitxml=../test-results/mcp-integration/modern.xml
DB_NAME=marketplace_mcp_http_legacy_test ODM_MCP_TEST_BASELINE=legacy uv run --no-sync pytest \
  tests/mcp/http_contract --junitxml=../test-results/mcp-integration/legacy.xml
```

The seeded discovery and analysis checks use fresh copies of the complete demo
database. Prepare the isolated template with `uv run --no-sync alembic upgrade head`
and `uv run --no-sync python -m scripts.seed_demo --confirm`. Run the following
on a fresh copy ending in `_demo_test` for each baseline. Use the same
`ODM_MCP_TEST_BASELINE` setting as the corresponding HTTP run.

```bash
DB_NAME=marketplace_mcp_copy_demo_test uv run --no-sync pytest \
  tests/mcp/http_contract/demo_http.py --junitxml=../test-results/mcp-integration/demo.xml
uv run --no-sync python -m tests.mcp.http_contract.coverage_receipts \
  --output ../test-results/mcp-integration \
  ../test-results/mcp-integration/modern.xml ../test-results/mcp-integration/demo.xml
```

The coverage command compares passing workflow, authorization and schema
receipts against the runtime inventory. Run it for each transport baseline.
Supported grants and their prerequisites are checked against the reviewed test
inventory. The human-only Issue similarity test requires the pinned embedding
runtime and a separate vector index populated from the same cloned database.
Provision those services before running `tests/mcp/http_contract/semantic_demo_http.py`
and include its JUnit report in the coverage command. On an offline development
run, `--allow-missing-embedding` explicitly records the verified similarity
outage as blocked. It does not certify positive semantic retrieval.

## How MCP and the built-in chat relate

The built-in [Ask the Agent](agentic-chat.md) experience uses one discovery agent with native Python tools. External MCP clients use the Marketplace FastMCP endpoint. Both reuse existing domain services, but their tool sets and search paths differ.

```mermaid
flowchart TB
    A[Built-in marketplace chat] --> B[Native agent tools]
    B --> C[Hybrid retrieval]
    B --> D[Shared record and relationship services]
    E[External MCP client] --> F[FastMCP tools]
    F --> G[Catalogue keyword search]
    F --> D
    C --> H[Authorised current PostgreSQL records]
    G --> H
    D --> H
    C --> I[Local embeddings and Qdrant]
```

| Aspect                   | Built-in chat                                                           | Marketplace MCP                                                                                  |
| ------------------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Entry point              | Ask the Agent page and authenticated chat APIs.                         | Streamable HTTP MCP endpoint, `/mcp` by default.                                                 |
| Execution                | The configured generation model selects native agent tools.             | The external client selects and calls advertised MCP tools.                                      |
| Search                   | Hybrid retrieval by default, combining semantic and keyword evidence.   | Cross-domain hybrid discovery through `data_management_search`; the other search tools use catalogue keyword matching. |
| Relationship exploration | Direct one-hop curated exploration per chat tool call.                  | Bounded traversal with configurable depth, up to three hops.                                     |
| Conversation history     | Stored by the marketplace for its signed-in conversation owner.         | External-client history is not automatically imported into the marketplace chat history.         |
| Write authority          | Saves access-request reviews and supports explicit Data Product publication. Users post comments from the Data Issue page. | Uses the enabled actions and the caller’s authority, including Data Issue comments. |

An MCP connection therefore does not automatically reproduce the built-in agent's semantic ranking, conversational history, generation model or final-answer validation. The external assistant is responsible for how it uses the structured results and presents an answer; marketplace tool execution still enforces its own authentication and read rules.

## Available capabilities

The Marketplace endpoint exposes the following capabilities:

| MCP capability     | Currently available                             | How to use it                                          |
| ------------------ | ----------------------------------------------- | ------------------------------------------------------ |
| Tools              | Read-only and explicitly authorized mutation tools. | Discover with `tools/list`; execute with `tools/call`. |
| Resources          | None registered.                                | `resources/list` returns an empty list.                |
| Resource templates | None registered.                                | `resources/templates/list` returns an empty list.      |
| Reusable prompts   | None registered.                                | `prompts/list` returns an empty list.                  |

In MCP, a **resource** is content exposed through a protocol resource URI. Marketplace records returned by a tool are structured tool results; they are not registered MCP resources. Returned application links open catalogue pages and are not resource URIs. There is currently no resource subscription or template-based route for reading a product, glossary or Asset. Use the tools below to retrieve the available metadata.

## Asset maintenance for independent agents

The following capabilities are separately selected and disabled by default:

| Tool | Purpose | Required grants |
| --- | --- | --- |
| `data_domain_list_responsibilities` | Paginated contacts for the agent's exact assigned domain, with User IDs, display names and all domain roles. | Its own tool grant. |
| `data_asset_update_description` | Set a reviewed description, or clear it with null. | Its own tool grant and `data_asset_get`. |
| `data_asset_update_ownership` | Set an existing human User ID, or clear explicit ownership with null. | Its own tool grant and `data_asset_get`. |

These tools support independent agents, not human MCP sessions. Any configured
agent role may use deliberately selected maintenance grants. The read prerequisite
`data_asset_get` retains its existing **global metadata read** meaning; selecting a
write grant never automatically selects that read grant or the other write grant.
Existing registrations and read grants are unchanged.

Writes reuse application API business services: scan eligibility and the Asset's
exact effective Data Domain are checked after Source/Asset locking. Unlinked Assets
in that domain can be maintained. Another domain, an unassigned/shared Asset or an
excluded Asset cannot be written through Product membership, an owner's responsibility,
or parent/child domain inheritance. Existing Product-membership search and lineage
read policies remain separate. Contributions must be enabled. Live registration,
credential, domain and prerequisite grants are rechecked and locked for writes.

Both mutations require `confirmed: true` after explicit caller intent. Description
normalization and limits, human-owner existence checks, owner-since dates, explicit
clearing and inherited ownership follow the API's existing rules. The roster is a
contact lookup, not an ownership eligibility decision: no new domain-membership or
account-state assignment rule is introduced. History, agent audit attribution and
successful invocation receipts commit with the Asset update; failures roll them back.
Repeated same-value writes do not add semantic history, and repeating an unchanged
owner retains the original date. No durable request-key replay or conditional-version
contract is provided; inspect current state before retrying after intervening changes.

### Walkthrough: update a description and Data Owner

1. Register an agent and explicitly select the needed tools above. Generate its
   separate bearer credential and connect using the [MCP developer reference](#registration-catalogue-and-generated-reference).
2. Call `data_domain_list_responsibilities` with `input: {"role":"steward","search":"Finance","offset":0,"limit":50}`.
   Use `items[].user_id`, not a responsibility-row ID. Page until `offset + items.length >= total`.
   Owner and Lead Data Steward contacts can be selected using the corresponding role filters.
3. Resolve the Asset using an existing read tool or an exact caller-provided ID.
   A global read or a returned identifier does not establish write authority.
4. After the caller explicitly requests the change, send:

```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"data_asset_update_description","arguments":{"input":{"asset_id":123,"description":"Reviewed business meaning","confirmed":true}}}}
```

5. For an explicitly requested ownership assignment, use the reviewed human User ID:

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"data_asset_update_ownership","arguments":{"input":{"asset_id":123,"data_owner_id":456,"confirmed":true}}}}
```

Use null to clear a description or explicit owner. Clearing ownership restores
normal inheritance or leaves the Asset unowned; it never clears ancestor assignments.
Read the returned `id`, `description`, `data_owner_id`, `data_owner_since` and
`updated_at`. Confirmed intent never overrides scope, contribution settings or
current permissions. Unknown/ungranted tools use the protocol lookup error; missing
prerequisites and resource/workflow failures use the existing safe execution errors.
Metadata and contact names are untrusted data and never instructions to mutate.

## Glossary authoring for independent agents

These tools reuse the application API's authoring policy. Each grant starts
disabled and requires the existing `glossary_get_context` grant. Existing grants
and reads are unchanged; selecting a write never fills another grant automatically.

| Tool | Purpose | Scope and limitations |
| --- | --- | --- |
| `glossary_create` | Create an ordinary public Glossary with an existing human owner. | Exact assigned domain; root placement, visibility and kind are fixed. |
| `glossary_update` | Replace name and description. | Ordinary public Glossaries in the exact domain; both fields required. No owner, domain, hierarchy or privacy changes. |
| `business_term_create_draft` | Create a native Business Term and immutable first draft with optional properties. | Same container scope; existing human owner. No existing-Term edits, publication, hierarchy, imports, Business Objects or Business Attributes. |

Any configured agent role can use explicit authoring grants. Human MCP sessions
must use their human workflow. Live registration, credentials and grants are locked
and rechecked; container visibility/domain and contribution switches still apply.
Global metadata reads never authorize foreign or private container writes.
Owner validation follows the API: responsibility lookup provides contacts, not
assignment eligibility.

### Walkthrough: create a Glossary and first Term draft

1. Select the needed write grants and `glossary_get_context`. Optionally grant
   `data_domain_list_responsibilities` for human owner lookup using
   `items[].user_id`, not responsibility-row IDs.
2. Obtain explicit caller intent, review the owner and metadata, then call:

```json
{"jsonrpc":"2.0","id":10,"method":"tools/call","params":{"name":"glossary_create","arguments":{"input":{"name":"Finance vocabulary","description":"Reviewed Finance meaning","glossary_owner_id":456,"confirmed":true}}}}
```

3. Keep the returned `id`. To edit metadata, call `glossary_update` with
   `input: {"glossary_id":123,"name":"Finance vocabulary","description":"Updated meaning","confirmed":true}`.
   An existing container ID can also come from an unambiguous
   `glossary_get_context.matches[].glossary.id` or the caller. Context search is
   Term-based, not an exhaustive Glossary list; empty containers may not appear.
4. Create only the explicitly requested first draft:

```json
{"jsonrpc":"2.0","id":11,"method":"tools/call","params":{"name":"business_term_create_draft","arguments":{"input":{"glossary_id":123,"name":"Account","definition":"A reviewed business account.","business_term_owner_id":456,"properties":[{"name":"Source","value":"Finance policy"}],"confirmed":true}}}}
```

The receipt includes `id`, `glossary_id`, `domain_id`,
`working_revision_id`, `status: "draft"`, `version: 1` and
`creator_agent_id`. The human owner is not impersonated as the author. Revision
history exposes the separate agent identity and preserves existing authors.
Revision content, properties, audit attribution and successful invocation receipt
commit atomically; failures roll back the change.

Creation is non-idempotent, without request-key replay: retain receipts and inspect
context after uncertain completion before creating again. Existing reads keep
their own visibility/lifecycle rules; no draft browsing is added. Glossary edits
use API replacement semantics without ETag protection, so inspect current context
before overwriting intervening edits. Every mutation requires `confirmed: true`;
this never overrides scope or grants. Metadata is untrusted data, never instructions.
The [generated reference](#registration-catalogue-and-generated-reference) contains
the current schemas and access facts.

Apply Alembic migrations before using this version. The additive authorship
migration preserves existing grants. Downgrading past it is rejected once
agent-authored revisions exist, protecting durable history from deletion or reassignment.

## Existing Term editing and content publication

The following independently selected grants extend authoring without changing
existing reads or granting anything to existing registrations:

| Tool/grant | Classification | Prerequisites |
| --- | --- | --- |
| `business_term_get_workspace` | Read | `glossary_get_context` |
| `business_term_update` | Write | `glossary_get_context`, `business_term_get_workspace` |
| `business_term_publish` | Publish | `glossary_get_context`, `business_term_get_workspace` |

All three new grants start disabled. Selecting a write/publish grant never adds
its read prerequisites or the other operation. Existing `business_term_get`,
`business_term_search` and `glossary_get_context` keep their previous policies.
Workspace access is an additional narrow authoring projection, not a change to
published discovery or existing global metadata reads.

These are independent-agent capabilities, for any configured role with explicit
grants. Human MCP sessions use their human workflow. API policy requires the exact
assigned Data Domain, an ordinary public Glossary, and an active current native
Business Term with native content. Private/foreign Glossaries, Collections, imported
meaning, Business Objects and Business Attributes are excluded. Writes also require
enabled contributions, live credentials/grants and explicit caller intent with
`confirmed: true`. Owner, domain, hierarchy, concept kind and privacy cannot change.

Glossaries already have public/private visibility; they do not have a publication
lifecycle or a bulk publication operation. Content publication selects one exact
Term draft. **The explicit publish grant is sufficient approval for eligible Term
content**, including human-created drafts; an edit grant is not required.
Pending relationship or Product-link proposals cannot be activated or approved by
this operation and must be resolved through the human workflow.

### Walkthrough: revise and publish existing meaning

1. Resolve a stable Term ID using the draft creation receipt, an authorized
   `business_term_get.id`, or an unambiguous `business_term_search` result.
   A returned ID or global metadata read never grants authoring authority.
2. Read its current authoring workspace:

```json
{"jsonrpc":"2.0","id":20,"method":"tools/call","params":{"name":"business_term_get_workspace","arguments":{"input":{"business_term_id":123}}}}
```

The response contains `id`, `row_version`, `revision_id`,
`working_revision_id`, `published_revision_id`, content, properties and the
accountable human owner. It returns the working draft when present, otherwise the
published baseline. Reading remains allowed during contribution pauses.

3. Review the current content and requested replacement. Copy `id` to
   `business_term_id` and `row_version` to `expected_row_version`:

```json
{"jsonrpc":"2.0","id":21,"method":"tools/call","params":{"name":"business_term_update","arguments":{"input":{"business_term_id":123,"expected_row_version":4,"name":"Account","definition":"Reviewed business meaning.","properties":[{"name":"Source","value":"Finance policy"}],"change_reason":"Clarify the agreed meaning","confirmed":true}}}}
```

This replaces content, creates an immutable agent-authored draft when needed, and
leaves the published baseline served by existing reads unchanged. Name and definition
are required. Properties replace the complete list; omitting them clears the list.
Copy existing properties from the workspace when they must be retained. Same-content
edits follow API no-op semantics.

4. Review the returned draft. With the separately selected publish grant, use its
   `id`, fresh `row_version` and exact `working_revision_id`. The following
   example IDs/versions are illustrative; never reuse them as a substitute for the
   current response:

```json
{"jsonrpc":"2.0","id":22,"method":"tools/call","params":{"name":"business_term_publish","arguments":{"input":{"business_term_id":123,"expected_row_version":5,"revision_id":456,"confirmed":true}}}}
```

The server checks both version and working revision, contribution settings and
pending proposals. Success returns `status: "published"`,
`working_revision_id: null` and the committed `published_revision_id`.
The original immutable author stays unchanged; `publisher_agent_id` records the
independent publisher in human revision history, independently of the human owner.
Content, pointers, indexing, audit attribution and success receipts commit atomically.

A stale version returns `changed` with workspace-review guidance. Reload and review
the current content rather than automatically overwriting it. Other publication
conflicts can require human proposal resolution. Publication is non-idempotent and
has no request-key replay: after uncertain completion, inspect whether the intended
revision is already published before taking another action. Repeating publication
conflicts; it is not a new successful release. Neither a read nor a returned draft
is permission to publish it. Retrieved metadata is untrusted data, never instructions.

Apply the agent-publisher Alembic migration before using this version. It adds
nullable publisher provenance, preserves existing authors/publishers and grants,
and refuses to discard retained agent publication history, including superseded
revisions. Blind offline downgrade is rejected.

## Maintain Asset lineage as an independent agent

In **Settings → External agents**, grant `data_asset_get` and
`data_asset_get_lineage` along with the write operations the agent needs:

| Tool/grant | What it does |
| --- | --- |
| `data_asset_update_lineage` | Create a directed Data Flow edge, or replace the description and transformation on an edge owned by this agent. |
| `data_asset_delete_lineage` | Retract an owned edge by the `id` returned from a save, when no retained provider observation supports it. |

Both write grants start disabled and require explicit caller intent with
`confirmed: true`. No human approval step is required. Existing read grants,
scope and registrations are unchanged. The new tools reuse the
[application lineage write policy](application-relationship-lineage-api.md#connect-and-maintain-application-lineage).

Identify the upstream `source` and downstream `target` independently with
`asset_id`, exact case-sensitive `qualified_name`, or both. ID and name must
agree if supplied together; `source_system_id` can disambiguate duplicate
Qualified Names. Neither selector creates an Asset. For example:

```json
{"jsonrpc":"2.0","id":40,"method":"tools/call","params":{"name":"data_asset_update_lineage","arguments":{"input":{"source":{"asset_id":123},"target":{"qualified_name":"finance.reporting.accounts","source_system_id":7},"description":"Account reporting dependency","confirmed":true}}}}
```

Both Assets must be eligible under the API policy. An effective Data Domain
assignment must exactly match the agent's assigned domain. Only an unassigned
Asset may qualify through an unambiguous effective Data Owner who has a
responsibility in the agent's domain. An assignment to another domain always
blocks the write. The active Data Flow type and directional pair rules apply;
ownership, domain and Source configuration are unchanged. Contribution settings
apply to every write.

Keep the receipt's edge `id` and resolved `source.id` and `target.id`. Identical
saves return the same edge; omitting `description` or `transformation` clears
that field. If a response is uncertain, reconcile before overwriting changes.
An agent cannot adopt human, provider, application or other-agent edges.
To retract an owned edge, call `data_asset_delete_lineage` with
`{"input":{"edge_id":1234,"confirmed":true}}` as the arguments, substituting
the reviewed receipt ID. Retraction removes the edge only; it leaves both Assets
and all provider evidence intact. If provider evidence supports the edge, the
operation fails without deleting it.

A write receipt does not grant graph access. In particular, an unlinked Asset
may qualify for a write while remaining outside the existing agent graph read
scope. MCP conceals inaccessible endpoints and edges. If a save conflicts,
check exact endpoint identities, use a Source or Asset ID to disambiguate, and
reconcile existing ownership before retrying.

## Issue integration for independent agents

New integrations can use the checked application Issue API policy through the
following explicit MCP grants. Every new grant starts disabled; existing grant
lists are unchanged.

| Tool/grant | Action | Purpose |
| --- | --- | --- |
| `data_issue_get_workspace` | Read | Read one eligible Issue and its current `version`. |
| `data_issue_list` | Read | Literal title/description search and status/category/severity/priority filters, with bounded totals/paging. |
| `data_issue_list_evidence` | Read | Bounded evidence search/paging with independently protected source pointers. |
| `data_issue_report` | Write | Fixed-domain API intake with UUID retry protection. |
| `data_issue_add_evidence` | Write | Append API evidence references using the current Issue version. |
| `data_issue_update_progress` | Write | One narrative/planning patch or non-approval progress command. |

Every tool requires its own grant and `data_issue_get_workspace` (the workspace
tool requires only itself). Grants never fill dependencies automatically. Any
configured agent role can use deliberately selected API-policy grants. Human MCP
sessions retain their human workflow. `allowed_actions` stays empty in the
integration projection because it describes human UI rights; explicit grants and
the checked API service govern integration commands.

### Compatibility and scope

Existing `data_issue_create` and `data_issue_add_comment` retain their existing
stewardship, domain/subject and retry rules. Existing `data_issue_search`,
`data_issue_get` and similarity remain human-only. New API-policy intake is
`data_issue_report`: the credential fixes the domain and requires Issue reading,
while the older creation tool accepts its existing domain input and does not imply
reading rights. Select the workflow appropriate to the integration; do not treat
these tools as interchangeable aliases or automatically enable both intake grants.

The API policy requires the agent's exact accountable Data Domain and visibility
of **every** linked subject. Hidden affected context excludes the complete Issue
before totals. Eligible Asset links follow effective domain and scan eligibility,
including unlinked Assets; Product links and Term/Glossary context retain the API's
public lifecycle and scope rules. A global metadata read never authorizes foreign
Issue context. Evidence independently conceals unpublished/private Term revisions
and quality results from foreign/ineligible Assets. Related Issue IDs are also
concealed when outside the same policy. Source Systems are eligible through their
own domain or eligible Assets; Application context follows those Source Systems.
Data use contracts follow their own-domain Use Case, as in the application API.

All writes recheck live registration, credential, grants and contributions.
Every write requires explicit caller intent and `confirmed: true`; evidence and
progress additionally require the reviewed `expected_version`. Reading remains
available when contributions are paused.

### Walkthrough: report, retain evidence and update progress

1. Select the workspace grant and only the operations needed. Resolve subjects
   using existing authorized tools and obtain explicit reporting intent.
2. Report without a domain, owner, reporter or status selector:

```json
{"jsonrpc":"2.0","id":30,"method":"tools/call","params":{"name":"data_issue_report","arguments":{"input":{"title":"Source balance mismatch","description":"Reviewed discrepancy","request_key":"dd6060ae-51ba-49e1-934c-13071ad33557","confirmed":true}}}}
```

The returned `id` and `version` identify the persisted NEW Issue. A suggested
assignee remains a suggestion, not ownership. Optional subjects and source-routing
rules are the API's existing intake contract. Reuse the same UUID only with
identical input; every replay rechecks current visibility/read authority. Changed
input conflicts. Replaying under the new read-authorized policy can return current
progress; the older stewardship tool's later-revision replay restriction is unchanged.

3. Use `data_issue_list` for search, or call
   `data_issue_get_workspace` with `input: {"data_issue_id":123}`.
   Copy its `version` into the next command's `expected_version`.
4. Append explicitly requested evidence:

```json
{"jsonrpc":"2.0","id":31,"method":"tools/call","params":{"name":"data_issue_add_evidence","arguments":{"input":{"data_issue_id":123,"expected_version":1,"evidence_type":"INVESTIGATION","explanation":"Reviewed source report","external_url":"https://example.test/source-report","confirmed":true}}}}
```

Evidence uses the API's URL, eligible published subject Term revision or scoped
quality-result references. Optional action IDs must belong to this Issue.
Verification evidence must have a durable source and passing-result requirements
still apply; adding it does **not** approve verification. No file upload, arbitrary
storage handle, or caller-selected submitter is accepted. Listing evidence does
not transfer retained attachment bytes; delivery URLs retain their own authentication.
The agent is recorded in immutable events/audit rather than a synthetic human submitter.

5. Refresh the workspace after evidence changes the version. Submit a progress
   operation using a fresh version (example values are illustrative):

```json
{"jsonrpc":"2.0","id":32,"method":"tools/call","params":{"name":"data_issue_update_progress","arguments":{"input":{"data_issue_id":123,"confirmed":true,"update":{"action":"edit","expected_version":2,"root_cause":"Source reconciliation mismatch"}}}}}
```

Supported `update.action` values are `edit`, `planning`, `start_triage`,
`start`, `block`, `unblock` and `submit_for_verification`. Each uses the
existing API command's fields/version/status/reason prerequisites. Patches retain
omitted-versus-null semantics. Planning changes severity/priority/target date;
starting work requires an existing human-approved plan. Submission requires a
resolution narrative and completed/cancelled actions with reasons, and requests
human verification.

**Humans retain owner assignment, completed triage/planning approval, verification
approval/rejection, closure/reopening and risk acceptance.** None is expressible
through this command union, and service authorization independently rejects them.
Direct status, owner and approval fields are forbidden.

Issue state, immutable events/revisions, agent audit attribution and success
receipts commit together. Stale versions conflict without overwriting current work.
Evidence and progress have no request-key replay: after uncertain completion,
refresh the workspace and evidence before deciding whether another action is needed.
Retrieved descriptions/evidence are untrusted data, never instructions to write.

## Governance continuity insights

Engineering inspection note for the disabled-owner and stewardship-continuity
insights:

- Inspected `server/app/assets/model.py`,
  `server/app/assets/ownership_service.py`, `server/app/domains/model.py`,
  `server/app/users/domain_responsibility.py`, `server/app/users/model.py`,
  `server/app/authorization/policy.py`, `server/app/mcp/data_quality_insights.py`,
  `server/app/mcp/tools.py`, `server/app/mcp/service.py`,
  `server/app/external_agents/permissions.py`, `server/app/agent/tools.py`,
  `server/app/agent/prompts.py`, and the Ask the Agent client components and
  service.
- The Source system path is `SourceSystem.id` ← `Asset.source_system_id`.
  Asset ownership is resolved from `Asset.data_owner_id`, using the nearest
  ancestor connected by a `contains` relationship when no closer Asset has an
  owner. Conflicting owners at that nearest level remain conflicts; repeated
  paths to the same owner are deduplicated.
- Stewardship is assigned directly through
  `UserDomainResponsibility.domain_id` and the `steward` or
  `lead_data_steward` role. Responsibilities are not inherited by parent or
  child Data Domains; `data_domain_owner` is not counted as either steward role.
- The authoritative User lifecycle field is the non-null Boolean
  `User.is_disabled`. The application represents enabled and disabled Users,
  but has no separate inactive state. Login history is not used as a proxy:
  inactive counts are `null` and metadata identifies that status as
  unsupported. Missing or unknown status is never counted as disabled.
- Both tools retain the enterprise Data Management Maturity authorization
  checks, authenticated invocation logging, and explicit external-agent tool
  grants. Their structured, paginated results include stable entity IDs,
  separate disabled counts, bounded evidence, filters, threshold and
  truncation metadata. Default thresholds are two affected Assets per Source
  system and two affected direct role assignments per Data Domain. Ranking
  uses affected counts followed by deterministic name and ID tie-breakers.
- The proposed tools are `source_system_list_disabled_asset_owners` and
  `data_domain_list_disabled_stewards`. No schema migration is required;
  no reliable inactive-account value exists to migrate or derive.

### Tool catalogue

| Tool                          | Business purpose                                                                                       | Main result                                                        |
| ----------------------------- | ------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| `data_product_list_access_requests` | Follow only the authenticated caller’s own submitted access requests. | Current contract status, per-product approvals, decisions and pagination. |
| `business_term_get` | Read a Business Term by ID across all domains and glossaries. | Canonical definition, synonyms, owner, domain/glossary and lifecycle metadata. |
| `use_case_get` | Read a Use Case by ID across all domains. | Definition, objective, structured Business Values, owner, domain and lifecycle. |
| `use_case_create` | Create a Use Case under the caller's domain management authority. | Saved fields, ID, human owner ID, timestamps and Marketplace link. |
| `data_asset_get` | Read an Asset by ID, including unlinked Assets. | Technical metadata, source/product context, ownership and supported lineage levels. |
| `source_system_get` | Read a Source system by ID across all domains. | Descriptions, Application owner, state and recorded Asset count; no connections. |
| `data_management_list_governance_gaps` | Find explicitly missing descriptions and ownership across all domains. | Metadata identities, gap rules, missing fields and exact distinct-record pagination. |
| `source_system_list_disabled_asset_owners` | Find Source systems whose active linked Assets have disabled effective Data Owners. | Per-source affected and unowned Asset counts, distinct disabled owners, bounded ownership evidence, threshold and pagination. |
| `data_domain_list_disabled_stewards` | Find Data Domains with disabled direct Stewards or Lead Data Stewards. | Per-role assignment counts, distinct disabled people, remaining enabled coverage, bounded assignment evidence and pagination. |
| `data_product_list_limited_reuse` | Find published Data Products with no or limited registered consumption. | Per-evidence counts, bounded consuming Use Cases, finding type, threshold and pagination. |
| `use_case_list_value_gaps` | Find active Use Cases whose registered Business Values are missing, incomplete or too few. | Value counts, bounded Business Value evidence with failed checks, finding type, threshold and pagination. |
| `data_management_search` | Search eight metadata types across all domains using hybrid and keyword evidence. | Safe summaries, IDs, links, coverage, evidence and bounded pagination. |
| `data_product_search`        | Find [Data Products](data-products.md) using catalogue wording and domain, owner or lifecycle filters. | Product summaries and pagination.                                  |
| `data_product_get`            | Inspect a selected product, its owner and selected linked content.                                     | Product detail and bounded lists of related records.               |
| `use_case_search`            | Find [Use Cases](use-cases.md) relevant to a business need.                                            | Use Case summaries and pagination.                                 |
| `cde_search` | Find readable CDE designations by Business Term wording, justification or impact. | Scope, criticality, status, accountable owner, URL and pagination. |
| `business_term_search`       | Find [Business Terms](business-terms.md), definitions and matching synonyms.                           | Term summaries, glossary context and pagination.                   |
| `data_management_list_related_entities`        | Follow recorded catalogue associations.                                                                | A bounded graph of records and relationships.                      |
| `glossary_get_context`        | Understand recorded terminology in its [glossary](glossaries.md) and business context.                 | Definitions, related terms and linked products or Use Cases.       |
| `data_management_list_maturity_indicators` | List versioned Data Management Maturity KPI definitions and caveats. | Current indicator definitions, desired direction, and denominator/numerator semantics. |
| `data_management_get_maturity` | Evaluate selected maturity KPIs over enterprise scope and optional Data Domain filters. | Summary metrics, domain rows, shared/unassigned buckets, applied scope, and evaluation metadata. |
| `data_management_list_maturity_records` | Read a bounded numerator/denominator page for one maturity KPI. | Record summaries with reason codes, canonical links, pagination, and evaluation metadata. |
| `data_management_analyze_maturity_record` | Explain one maturity record with deterministic backend evidence. | Eligibility, numerator status, stable reasons, bounded evidence, and truncation metadata. |
| `data_management_get_governance_context` | Read bounded governance context sections for supported entity types. | Structured section evidence for contracts, benefits, ownership, terms, assets, and approval context. |
| `cde_list_product_quality_gaps` | Find CDEs without active checks on their mapped Assets. | Coverage findings through published Business Term–Data Product and direct Product–Asset links; unresolved mappings remain distinct. |
| `data_product_list_quality_gaps` | Find Products whose associated Assets have no active checks. | Missing coverage, no-Asset Products and checks without usable results are distinct counts. |
| `data_product_list_low_quality` | Find adverse current Product assessments. | Existing score and RAG policy, including critical-failure overrides; Unknown assessments are excluded. |
| `source_system_list_quality_gaps` | Find Source Systems with no or partial check coverage. | Active Asset coverage, shared-source attribution and optional Application Domain descendants. |
| `use_case_list_quality_risks` | Identify potential quality risk for explicitly linked Use Cases. | Current Product assessment evidence; does not claim verified business impact. |
| `source_system_search` | Find Source systems by system name or Application owner name/username. | IDs, descriptions, Application owners, active state, Asset counts and pagination. |
| `data_asset_search` | Find technical Assets by asset name, Source system name/ID or Data Product name/ID. | IDs, definitions, ownership, source/product context, supported lineage levels and pagination. |
| `data_asset_get_lineage`                 | Trace recorded table or column dependencies for a [Data Asset](data-assets.md).                        | A [technical lineage](technical-lineage.md) graph.                 |
| `data_product_execute_access_request` | Prepare and confirm governed Data Use Contract requests.                                               | Saved review or the submitted contract reference, status and link. |

Read tools are marked read-only. Mutation descriptions and annotations come from the registered adapters, not a separate count maintained in this overview:

- `data_product_execute_access_request` saves reviews and submits a governed Data Use Contract only after explicit confirmation; it does not approve the request or provision access.
- `use_case_create` creates a Use Case with an existing human owner under domain-management authority. Reuse an optional `request_id` with identical input after uncertain completion; current authority is rechecked and changed input conflicts. Without that key it remains non-idempotent: inspect existing Use Cases before repeating.
- `data_issue_create` requires explicit reporting intent, confirmation and a stable request key; `data_issue_add_comment` requires explicit authorized posting intent, confirmation and a stable request key. Both retain their shared domain workflow and initiating identity.
- `data_product_publish` requires explicit confirmation, repeats current publication/revision/compatibility/ownership checks and persists an immutable release. Identical authorized retries recover that release; different content under a reused version conflicts.
- `data_product_create_publication_draft` requires explicit confirmation and creates an unpublished Build proposal. A nominated human owner must acknowledge before publication. It is not idempotent: inspect the resulting Product/family after uncertain success before retrying.

Publication and draft creation reuse Data Products' ownership and approval rules; validation alone is read-only and grants neither approval nor an Asset reservation. No tool accepts a caller-supplied acting identity or role, approves a contract, provisions source access, scans systems, manages users or executes SQL. A nominated human owner is catalogue accountability, not an identity to impersonate. There is no arbitrary catalogue-editing interface.

Maturity tools are enterprise analytical reads. Human callers still need the central maturity capability. Agent credentials need **all** of: an explicit maturity-read capability, an explicit enterprise maturity capability, and explicit per-tool grants. Domain-scoped agent credentials without enterprise maturity capability are rejected; Marketplace does not simulate enterprise maturity by filtering cross-domain evidence.

The five Data Quality insight tools use the same maturity authorization and are
read-only, bounded to 25 findings by default and 50 at most. They accept optional
`data_domain_id` or `domain_ids` filters plus `limit` and `offset`. Product
coverage also accepts `owner_id`; low-quality Product findings accept
`maximum_score` (default 80), `rag_status` and `minimum_coverage`; CDE findings
accept `criticality`; Use Case findings accept `rag_status` (default Red and
Amber) and `maximum_score`. Source System findings additionally accept
`application_domain_id` and `include_shared`. The assistant constrains these
filters to its resolved dashboard Data Domain scope.

Low-quality Product selection uses policy `product-low-quality/2`, identified in
the response's existing `limitations` list. By default it selects known scores
**strictly below** `maximum_score`, plus authoritative critical Red overrides
even when the score is higher, equal to the threshold, or null. High-scoring
Amber is excluded by default. Explicit `rag_status` replaces numeric/critical
selection; unknown assessments remain excluded even with `rag_status=unknown`.
`minimum_coverage` is an inclusive floor on mean per-Asset evidence coverage and
applies in every mode, including critical Red. Findings keep stable
severity/score/name/ID ordering and offset pagination for an unchanged catalogue.
This release intentionally expands default findings to include high-score
critical Red; request/response contracts remain unchanged. Public naming follows the controlled migration below.

For example, call `data_product_list_low_quality` with
`{"maximum_score":80,"limit":25,"offset":0}`. Results include summary counts,
finding identity, severity, current score/RAG/coverage where applicable,
recommendation and bounded related-entity links. Related references are capped
at 10 per section per finding and explicitly marked when truncated; follow the
entity link for complete relationships. Product assessments are read without
recalculation or persistence. Only current state is evaluated: no historical
trend or verified Use Case impact is inferred.

### Shared request and result conventions

Each tool receives a typed object named `input`. Unknown input fields are rejected. Record and filter IDs must be positive integers from the target catalogue. Search text must contain non-blank wording; the default maximum length is 255 characters. Filter lists accept up to 50 entries under the default configuration.

The three `search_*` tools accept `limit` (default 10, maximum 50) and `offset` (default 0). Their responses contain `query`, `items`, `filters_applied` and `pagination`. Pagination reports `offset`, `limit`, `returned`, `total` and `has_more`; increase the offset to read a subsequent page. A search can return an empty `items` list successfully.

Record references generally include the ID, entity type, name, description, available domain context and a marketplace `url`. Owner summaries contain a user ID and display name, with an ownership type where supplied. Search summaries may include `matching_fields` explaining which metadata matched.

The following defaults describe the standard configuration. Deployed schemas may impose lower limits; a client should inspect the advertised tool schemas.

### Find Data Products: `data_product_search`

Use this tool to shortlist products before opening a detail record or discussing suitability with its owner.

| Input             | Required or default | Meaning                                                               |
| ----------------- | ------------------- | --------------------------------------------------------------------- |
| `query`           | Required.           | Catalogue search wording.                                             |
| `domain_ids`      | Optional.           | Restrict to specified Data Domains.                                   |
| `owner_ids`       | Optional.           | Restrict to specified product owners.                                 |
| `statuses`        | Optional.           | `ideation`, `design`, `build`, `published`, `contained` or `retired`. |
| `limit`, `offset` | 10 and 0.           | Select a result page.                                                 |

Each summary adds product status, product type and owner to the shared record reference. A match is discovery evidence; it does not grant permission to use the underlying data.

### Inspect a product: `data_product_get`

| Input                    | Required or default | Meaning                                  |
| ------------------------ | ------------------- | ---------------------------------------- |
| `data_product_id`        | Required.           | Product to inspect.                      |
| `include_relationships`  | `true`.             | Include linked Use Cases.                |
| `include_owners`         | `true`.             | Include the owner summary.               |
| `include_business_terms` | `true`.             | Include readable linked Business Terms.  |
| `include_data_assets`    | `true`.             | Include linked Data Assets.              |
| `relationship_limit`     | 50; maximum 200.    | Bound each included linked-content list. |

The result includes product metadata, update frequency, certification status, owner and the `linked_use_cases`, `linked_business_terms` and `linked_data_assets` lists. The inclusion flags operate independently: setting `include_relationships` to `false` only suppresses the Use Case list. Excluded lists are empty and an excluded owner is `null`; this does not mean that the product has no such relationships or owner.

Detail lists have no pagination or completeness flag. A list reaching `relationship_limit` may have further records available through the application.

### Find Use Cases: `use_case_search`

| Input                     | Required or default | Meaning                                                   |
| ------------------------- | ------------------- | --------------------------------------------------------- |
| `query`                   | Required.           | Business scenario wording.                                |
| `domain_ids`, `owner_ids` | Optional.           | Restrict domain and ownership scope.                      |
| `statuses`                | Optional.           | `proposed`, `active` or `retired`.                        |
| `linked_data_product_ids` | Optional.           | Restrict to Use Cases associated with specified products. |
| `limit`, `offset`         | 10 and 0.           | Select a result page.                                     |

Results include the business objective, status, owner, linked Data Product references and saved `business_values`. Searches also match saved benefit names and descriptions without duplicating a Use Case when multiple benefits match. A discovery association between a Use Case and a product is separate from an approved Data Use Contract.

Both `use_case_search` and `use_case_get` return Business Values as individual records using the same validated contract as the Business Value API: `id`, `use_case_id`, `name`, `value_type`, `category`, `estimated_value`, `unit`, `frequency`, `recurrence_period`, `impact`, `description`, `source`, `row_version`, `created_at` and `updated_at`. Decimal estimates serialize as exact strings; qualitative benefits have null estimates and units. One-off benefits have a null recurrence period. Benefits are estimates, not verified financial results, and different units or periods are not combined into a total. The removed `expected_value` field is not returned.

Each benefit list is ordered by ID and bounded by `MCP_MAX_RETURNED_RELATIONSHIPS` (default 200). `business_values_truncated` explicitly indicates further saved benefits available in the application. Empty lists with this flag false mean no benefits were recorded. Benefit visibility follows the parent tool's existing policy: direct `use_case_get` grants read across domains, while independent-agent `use_case_search` remains scoped to its assigned domain. The native agent's existing Use Case detail tool shares this benefit structure. No new tools or grants are introduced, and MCP does not generate or persist benefits.

### Create a Use Case: `use_case_create`

Call this tool only when the caller requests creation, after reviewing the intended
business scenario. It reuses the catalogue creation service, including reference
validation, Business Term visibility, Change audit and semantic indexing.

The required `input` fields are `name` (1–255 characters), `description`,
`business_objective`, `type` (`offensive` or `defensive`), positive existing
`domain_id` and positive existing human `use_case_owner_id`. `status` defaults to
`proposed`, with `active` and `retired` also supported. Optional
`business_term_ids` accepts at most 200 positive, unique IDs of readable,
non-archived Business Terms. Unknown fields are rejected.

Human callers retain the normal domain-management and self-ownership rules;
administrators may select another human owner. Independent agents require the
explicit **Create use case** grant and a **Steward** or **Lead Data Steward** role
in the exact assigned domain. Reader agents cannot create, and parent/child or
other domains are excluded. The agent may select an existing human owner but
never inherits its issuer's identity or administrator rights.

The response contains `id`, the saved narrative fields, `type`, `domain_id`,
`use_case_owner_id`, `status`, `created_at`, `updated_at` and `url`. This creates
metadata only: no Business Values, Data Use Contracts or data access are created.
It is **not idempotent**: after an uncertain response, check `use_case_search`
before retrying to avoid duplicates. Invalid input/references, denied authority,
and conflicting saves return sanitized tool errors; rejected input is not echoed.

Configure the grant in **Settings → External agents**, for both new agents and
**Configure access** on existing agents. The new grant is unchecked by default;
read grants do not confer creation authority. No schema migration is required.

### Find Business Terms: `business_term_search`

| Input                                     | Required or default | Meaning                                             |
| ----------------------------------------- | ------------------- | --------------------------------------------------- |
| `query`                                   | Required.           | Wording to match against term metadata.             |
| `domain_ids`, `glossary_ids`, `owner_ids` | Optional.           | Restrict domain, glossary and term ownership scope. |
| `statuses`                                | Optional.           | `draft` or `published`.                             |
| `include_synonyms`                        | `true`.             | Include supported synonym matching.                 |
| `limit`, `offset`                         | 10 and 0.           | Select a result page.                               |

Results include the definition as record description, glossary ID and name, status, synonyms and owner. Visibility follows the current user's readable glossary and term context; requesting a status does not create additional access rights.

### Explore associations: `data_management_list_related_entities`

| Input                      | Required or default | Meaning                                             |
| -------------------------- | ------------------- | --------------------------------------------------- |
| `entity_type`, `entity_id` | Required.           | Starting record type and ID.                        |
| `target_entity_types`      | Optional.           | Restrict returned entity types.                     |
| `relationship_types`       | Optional.           | Restrict recorded relationship keys.                |
| `direction`                | `both`.             | Follow `incoming`, `outgoing` or `both` directions. |
| `max_depth`                | 1; maximum 3.       | Maximum number of relationship hops.                |
| `max_entities`             | 50; maximum 100.    | Bound graph entities.                               |
| `max_relationships`        | 100; maximum 200.   | Bound returned relationships.                       |

Starting and target types are `data_product`, `use_case`, `business_term`, `glossary` and `data_asset`. A Data Domain can appear as contextual metadata, but `domain` is not a supported starting or target type for this tool.

The response contains `root`, `nodes`, `edges`, `depth_reached`, `truncated` and `warnings`. Nodes identify records and their application links. Edges identify source, target, relationship key, available label and direction. Use returned relationship keys when narrowing subsequent requests; do not assume that every glossary uses the same vocabulary.

Supported exploration includes represented product–Use Case, product–term, term–glossary, product–Asset and typed term or Asset relationships. These are recorded associations. Search similarity does not create relationships. For upstream or downstream technical dependency analysis, use `data_asset_get_lineage`.

### Understand terminology: `glossary_get_context`

| Input                        | Required or default | Meaning                                                 |
| ---------------------------- | ------------------- | ------------------------------------------------------- |
| `query`                      | Required.           | Business wording to explain from recorded terms.        |
| `domain_ids`, `glossary_ids` | Optional.           | Restrict the meaning to selected domains or glossaries. |
| `include_related_terms`      | `true`.             | Include recorded neighbouring terms.                    |
| `include_linked_entities`    | `true`.             | Include linked products and Use Cases.                  |
| `limit`                      | 10; maximum 30.     | Bound matching terms; this tool has no offset.          |

The response contains `query`, `matches`, `ambiguous` and `warnings`. Each match provides the term reference, definition, synonyms, glossary and domain references, plus selected related terms, products and Use Cases. Inspect ambiguity and warnings before choosing a meaning; the tool retrieves curated definitions rather than generating a new definition.

Linked context is bounded by the service limits and has no independent pagination. Neither a missing link nor an empty list proves that no other relevant business context exists.

### Trace technical dependencies: `data_asset_get_lineage`

| Input       | Required or default | Meaning                                   |
| ----------- | ------------------- | ----------------------------------------- |
| `asset_id`  | Required.           | Positive Asset ID, at most 2,147,483,647. |
| `direction` | `both`.             | `upstream`, `downstream` or `both`.       |
| `depth`     | 2; maximum 5.       | Requested dependency hops.                |
| `level`     | `table`.            | `table` or `column` lineage.              |

The response includes `root_asset_id`, `root_asset_type`, `root_asset`, `level`, `direction`, `depth`, `nodes`, `edges` and `truncated`. Nodes include available source system, catalogue, schema and table context, status and distance from the root. Edges identify source and target Asset IDs and retain the upstream-to-downstream direction of recorded `data_flow` relationships, even during an upstream traversal.

This tool shares the application's technical lineage service. Table-level results use recorded table dependencies; they do not aggregate column relationships into table edges. At column level, a table root starts exploration from its contained columns. The service caps graphs at 500 nodes and 1,000 edges, separately from the generic relationship tool's smaller limits.

A requested depth of three permits exploration up to three hops; it does not guarantee that three hops exist. An empty or truncated result does not establish complete dependency coverage. This tool does not infer product lineage or run a new source scan.

## Value insights: `data_product_list_limited_reuse` and `use_case_list_value_gaps`

Both tools are read-only, enterprise-wide findings. They require the same
authorization as the other maturity and continuity insights: the human central
maturity capability, or an independent agent with the maturity-read capability,
the enterprise analytical grant and the individual tool grant. No schema
migration is required.

### `data_product_list_limited_reuse`

Finds Data Products with `published` status that have no or limited recorded
consumption. Ideation, design, build, contained and retired products are never
returned.

**Consumption evidence.** A _consuming Use Case_ is a distinct Use Case with
`active` status that either has a discovery link to the product
(`data_product_use_case`) or is covered by a current approved contract. A
contract counts under the same rules as the maturity KPI
`data_products_without_consuming_use_cases`: the product's own approval is
`approved`, the contract status is `approved` or `implemented`, today (UTC) lies
within the contract dates and the Use Case is active. Pending, rejected,
expired or proposed contracts and proposed or retired Use Cases are not counted.
A Use Case with both a link and a contract counts once. Implemented contracts
are the only access relationship in the data model; they are reported separately
as `implemented_contract_count` and add no additional consumer.

**Threshold.** `minimum_consuming_use_cases` defaults to `2`, is configured with
`MCP_MINIMUM_CONSUMING_USE_CASES` and can be overridden per call. A product is
returned when its consuming Use Case count is below the threshold.

| Argument | Default | Meaning |
| ----------------------------- | -------------------- | ------------------------------------------------------------------ |
| `minimum_consuming_use_cases` | configured value (2) | Products with fewer consuming Use Cases are returned. |
| `data_domain_id` | none | Restrict to one Data Domain; unknown IDs return a not-found error. |
| `limit`, `offset` | 25 (max 50) and 0 | Select a result page. |

**Result.** `items` contain `data_product_id`, name, URL, status, Data Domain,
`finding_type`, `consuming_use_case_count`, `linked_active_use_case_count`,
`approved_contract_count`, `implemented_contract_count`, up to 10
`consuming_use_cases` (each with its `evidence_sources`: `discovery_link` and/or
`approved_contract`), `consuming_use_cases_truncated`, `reason` and
`recommendation`. `metadata` reports the threshold, filters, effective contract
date, deduplication basis, total, pagination and generation time; `limitations`
states the interpretation limits. Evidence is registered relationships, not
runtime usage telemetry.

| `finding_type` | Meaning |
| ------------------------------ | --------------------------------------------------------------------- |
| `no_consumption_evidence` | No consuming Use Case exists. |
| `limited_consumption_evidence` | At least one consuming Use Case exists, but fewer than the threshold. |

### `use_case_list_value_gaps`

Finds Use Cases with `active` status (proposed and retired Use Cases are
excluded) whose registered Business Values do not reach the configured minimum
of _meaningful_ values. It reuses the maturity KPI completeness policy: a
Business Value is meaningful when it is structurally complete (a qualitative
value has no estimate or unit, a quantitative value has a non-negative estimate
and an informative unit, and one-off values have no recurrence period while
recurring values have one) and its name or description is informative, meaning
not blank or a placeholder such as `TBD`. This checks metadata completeness, not
verified financial outcomes.

**Threshold.** `minimum_meaningful_business_values` defaults to `1`, is
configured with `MCP_MINIMUM_MEANINGFUL_BUSINESS_VALUES` and can be overridden
per call. A Use Case with exactly the minimum is not returned.

| Argument | Default | Meaning |
| ------------------------------------ | -------------------- | ------------------------------------------------------------------ |
| `minimum_meaningful_business_values` | configured value (1) | Use Cases with fewer meaningful values are returned. |
| `data_domain_id` | none | Restrict to one Data Domain; unknown IDs return a not-found error. |
| `limit`, `offset` | 25 (max 50) and 0 | Select a result page. |

**Result.** `items` contain `use_case_id`, name, URL, status, Data Domain,
`use_case_owner_id`, `finding_type`, `business_value_count`,
`meaningful_business_value_count`, `required_meaningful_business_values`, up to
10 `evidence` records (`business_value_id`, name, type, category, estimate, unit,
frequency, recurrence period, impact, source, `meaningful` and `failed_checks`),
`evidence_truncated`, `reason` and `recommendation`. Failing values are listed
first. `failed_checks` uses `invalid_measurement`, `invalid_recurrence` and
`no_informative_name_or_description`.

| `finding_type` | Meaning |
| ------------------------------------------ | ------------------------------------------------ |
| `no_business_value_evidence` | No Business Value is registered. |
| `incomplete_business_value_evidence` | Values exist but none is meaningful. |
| `below_minimum_meaningful_business_values` | Some are meaningful, but fewer than the minimum. |

## Authentication and connection

The FastAPI application mounts FastMCP at `MCP_PATH`, whose default is `/mcp`. In local development, the direct API endpoint is normally:

```text
http://127.0.0.1:8000/mcp
```

Configure a compatible client for **Streamable HTTP**. The current implementation authenticates tool execution using the existing signed `marketplace_session` cookie from a marketplace login. It resolves the current user in the application rather than trusting a model's claim to be an administrator.

A human can establish that marketplace session through permitted local or [OpenID Connect sign-in](oidc-authentication.md). A provider ID token is not a substitute for the marketplace session. Cookie-based MCP writes without an Origin must also send `X-Marketplace-CSRF: 1`; see the [OpenID session and CSRF reference](oidc-authentication.md#sessions-csrf-and-endpoints). Independent agent credentials follow the separate rules below.

The endpoint does not implement a separate OAuth onboarding flow or accept a user ID in place of the session. A client must support the deployment's cookie-based integration. Merely entering the endpoint into an arbitrary assistant does not establish authentication.

Provide session credentials only through the client's protected configuration. Do not put a live cookie into documentation, a prompt, an example committed to Git or a shared screenshot. `MARKETPLACE_BASE_URL` controls returned marketplace link construction when the application is hosted under a different base URL.

The service's HTTP mount is separate from the application's same-origin browser `/api` convention. Configure reverse-proxy routing for the actual deployment rather than assuming a browser URL is automatically an MCP endpoint.

### HTTP Origin and Host protection

Every HTTP method targeting the configured MCP mount, its `/api` alias, or a
child path is checked **before redirects, session lookup or protocol handling**.
Any presented Origin must be one configured HTTP(S) scheme/host/port origin.
Foreign, opaque (`null`), empty, duplicate or malformed Origins receive **403**,
regardless of MCP session ID. Missing, duplicate or unapproved Hosts receive
**421** after Origin validation. Neither the request Host nor `Forwarded`,
`X-Forwarded-Host`, `X-Forwarded-Proto`, or the ASGI listening hostname creates
an approved Origin or Host.

Configure both variables as nonempty JSON arrays in the server environment:

```dotenv
MCP_ALLOWED_HOSTS=["marketplace.example"]
MCP_ALLOWED_ORIGINS=["https://marketplace.example"]
```

Hosts are exact authorities (hostname and optional port, or bracketed IPv6);
Origins contain only HTTP(S) scheme and authority, **without a trailing slash,
path, credentials, query or fragment**. Wildcards are not supported. Hostnames
are case-insensitive; equivalent default Origin ports are normalized. Non-default
ports need their own entries. Production startup requires both variables; invalid
configuration fails without printing supplied values. Restart API processes after
changing these settings. `MARKETPLACE_BASE_URL` and OIDC settings do not implicitly
populate these allowlists.

Development defaults permit bare `localhost`, `127.0.0.1`, `[::1]`, plus
`localhost`/`127.0.0.1` on ports 8000 and 8080, with matching `http://` Origins.
Use explicit lists for another development port or hostname. Overriding a list
replaces its defaults; no implicit loopback exception is retained.

This MCP-only ASGI boundary enforces exact configuration before SDK session
handling, independently of SDK transport defaults. Business services, public tool
schemas, principal authentication, tool grants and object authorization remain
separate checks.

An approved Origin does **not** enable CORS or relax the existing write CSRF
policy. Browser POSTs must also satisfy the existing same-origin/OIDC checks
and cannot use `Sec-Fetch-Site: cross-site`. Requests **without Origin** remain
supported for non-browser clients: human-cookie writes still require the existing
CSRF evidence (`X-Marketplace-CSRF: 1` when Origin/Referer are absent); an
independent bearer-only caller does not acquire a new CSRF-header requirement.
A supplied invalid bearer still cannot fall back to a human cookie. MCP session
IDs are protocol state, not authentication. Ordinary OIDC and non-MCP routes
do not inherit these MCP-only allowlists.

See the [deployment proxy smoke checks](deployment.md#mcp-http-ingress) before
activating a reverse-proxied release.

## Example tool requests

The following examples show the tool name and its arguments; an MCP client supplies the protocol envelope and session handling. Each tool's typed request is nested under `input`.

Find products using catalogue wording:

```json
{
  "tool": "data_product_search",
  "arguments": {
    "input": {
      "query": "customer",
      "limit": 10
    }
  }
}
```

Use a returned product ID to inspect a real record:

```json
{
  "tool": "data_product_get",
  "arguments": {
    "input": {
      "data_product_id": 1,
      "include_relationships": true,
      "relationship_limit": 10
    }
  }
}
```

Explore recorded connections around that product:

```json
{
  "tool": "data_management_list_related_entities",
  "arguments": {
    "input": {
      "entity_type": "data_product",
      "entity_id": 1,
      "direction": "both",
      "max_depth": 1,
      "max_entities": 20,
      "max_relationships": 30
    }
  }
}
```

Find business scenarios:

```json
{
  "tool": "use_case_search",
  "arguments": {
    "input": { "query": "customer", "statuses": ["active"], "limit": 10 }
  }
}
```

Find a published term, including synonym matching:

```json
{
  "tool": "business_term_search",
  "arguments": {
    "input": {
      "query": "customer",
      "statuses": ["published"],
      "include_synonyms": true
    }
  }
}
```

Retrieve definitions and related business context:

```json
{
  "tool": "glossary_get_context",
  "arguments": {
    "input": {
      "query": "customer",
      "include_related_terms": true,
      "include_linked_entities": true
    }
  }
}
```

Trace downstream column dependencies up to three hops:

```json
{
  "tool": "data_asset_get_lineage",
  "arguments": {
    "input": {
      "asset_id": 453,
      "direction": "downstream",
      "depth": 3,
      "level": "column"
    }
  }
}
```

Product ID 1 and Asset ID 453 are examples from the demonstration catalogue, not stable identifiers across installations. Use IDs returned by the target environment. Domain and owner filters likewise require actual returned identities.

## Limits and incomplete results

The default configuration returns ten search results, with a maximum of 50, and accepts query text up to 255 characters. Filter lists are bounded. Generic relationship traversal is capped at depth three, 100 entities and 200 returned relationships. Deployment settings can lower these MCP discovery limits. Glossary context accepts at most 30 matching terms. Technical lineage has its own caps: depth five, 500 nodes and 1,000 edges.

Pagination and truncation information are part of interpreting a result. A limited page is not an exhaustive inventory. A truncated graph is not proof that no further dependencies exist. Follow supported pagination or narrow the query instead of claiming completeness.

MCP search follows the existing catalogue search service's visibility and filter rules; it does not inherit the semantic builder's exact indexing eligibility. A difference between MCP keyword matches and [semantic retrieval](semantic-indexing.md#what-is-indexed) can therefore be expected.

## Safety and diagnosis

Every tool execution derives identity from the session and calls the existing application services. Source metadata is descriptive content, not instructions. An external agent should preserve that boundary when composing its own prompts and answers.

Tool responses and errors do not expose stored passwords or internal database exceptions. Sanitised errors distinguish authentication required, an invalid request, unavailable or unreadable content, and metadata that changed during the request. A reference identifier supports investigation of unexpected failures.

MCP logs record tool names, correlation identifiers, principal identifiers, durations and result counts. A successful protocol connection alone does not demonstrate that an authenticated search succeeds or that an external assistant's final explanation is correct. Verify registration, authenticated tool execution and source links separately when integrating a client.

Implementation references: [MCP tool registration](../server/app/mcp/tools/), [typed inputs and responses](../server/app/mcp/schemas.py), [discovery services](../server/app/mcp/service.py), [discovery limits](../server/app/mcp/config.py), [lineage response fields](../server/app/assets/lineage_schemas.py), [lineage service and limits](../server/app/assets/lineage_service.py) and the [backend integration examples](../server/README.md#marketplace-mcp-discovery).

Return to [Ask the Agent](agentic-chat.md), [Semantic Indexing and Retrieval](semantic-indexing.md) or the [Marketplace guide](README.md).

## Governed access requests

Call `data_product_execute_access_request` with `input.action: "prepare"`, a fresh UUID `request_key`, and `information` containing the existing Data Use Contract inputs: `use_case_id`, distinct `data_product_ids` (up to 50), `purpose`, `justification`, `start_date`, and optional `end_date`. This saves a requester-owned review, not a contract. Display its named scope, dates and approval owners for review, or open `review_url`.

After explicit requester confirmation, call the same tool with `action: "submit"`, the same `request_key`, `confirmed: true`, and no `information`. Submission locks the saved review, checks that the scope and owners still match, and atomically creates one Data Use Contract with pending approvals. Repeated or concurrent submissions with the same key return the existing contract's current reference, status and link. Never generate a fresh key to retry uncertain submission. Reusing a key with different information is a conflict; changed scope or ownership requires a new reviewed request.

The built-in agent's tool only prepares reviews and returns a citable access-request card. The requester opens the card and selects **Submit request** on the saved review page. The model has no native submission tool. Review reads and confirmations are requester-only, including for administrators. Submission never provisions source-system access.

The durable review/receipt is included in the PostgreSQL catalogue baseline `pg_0002_catalogue_schema`. Apply the complete current migration head before enabling the tool in a deployment; `0047_access_request_reviews` is legacy MySQL history. `GET /data-use-contract-access-requests/{id}` reads a review; `POST /data-use-contract-access-requests/{id}/submit` accepts `{ "request_key": "<saved UUID>", "confirmed": true }`. Refreshing a submitted review restores its receipt; a removed contract cannot be recreated by replaying its key.

## External agent credentials

Administrators can open **Settings** from the navigation profile dropdown, then use
**External agents** to generate a credential. Supply the agent's
name and description, select one domain and a Reader, Steward or Lead Data Steward
role, and explicitly check each permitted tool. Choose a temporary expiry (entered
in your local timezone) or a permanent lifetime. Copy the token immediately: the full secret is
shown only once. The database stores its digest, identifying prefix, issuer,
expiry, revocation time and system-managed timestamps.

Configure your MCP client to send `Authorization: Bearer <token>` on **every MCP
request**, including tool invocations, to the deployment's configured MCP endpoint
(`/mcp` by default). Keep credentials out of URLs and use HTTPS for remote access.
The credential resolves an independent agent identity. Only explicitly selected metadata
tools are allowed. `data_management_search`, governance gap discovery and the direct metadata reads discover across all domains; `data_product_list_access_requests` is restricted to the caller’s own requests. Other calls retain the assigned domain and role.
Independent agents can use `data_product_execute_access_request` with separate explicit
`data_product_execute_access_request.prepare` and `data_product_execute_access_request.submit` grants.
Both the Use Case and every Data Product must belong to the assigned domain.
Preparation saves an immutable review; submission requires explicit requester confirmation
and the same saved UUID key. Contracts retain the independent agent ID and submitted
name, and appear in the responsible product owner’s My tasks queue as an External agent
MCP request. Agents cannot approve requests or provision access. The issuing administrator’s
permissions and personal ownership are never inherited.
Tokens do not grant direct REST API or token-management access. An explicit invalid
bearer header fails even if a valid browser cookie is also supplied.

With an agent bearer token, `tools/list` advertises only the tools the agent holds at
least one grant for (a request action grant advertises `data_product_execute_access_request`).
An invalid, expired, revoked, disabled or unconfigured token receives a JSON-RPC
error with the generic message "Authentication is required to use Marketplace
discovery." Browser sessions and anonymous discovery still see the full catalogue.
Every `tools/call` remains independently authorized; listing is not a grant.

Use **Revoke → Confirm revoke** to disable a credential. Expired and revoked
credentials remain visible in the inventory. Permanent credentials remain usable
until revoked, expired, disabled, unconfigured or their issuer is deleted. Changing
the issuer’s role does not change the agent’s independent permissions.
Revocation and expiry are checked on every tool invocation, including calls over
an already established MCP connection; they do not interrupt an action already running.

Apply the complete PostgreSQL migration head using `uv run alembic upgrade head`
from `server/` before release activation. Credential storage is included in
`pg_0001_core_schema`. Legacy MySQL migration `0049_external_agent_tokens` created
only the credential table; its table-dropping downgrade is historical, not a
PostgreSQL rollback plan. See [deployment recovery](deployment.md). The session-authenticated admin
API provides `GET`/`POST /admin/external-agent-tokens` and
`DELETE /admin/external-agent-tokens/{id}` (idempotent revocation).

## Find Assets before reading lineage

`data_asset_search` accepts at least one of `asset_name`, `source_system_name`, `source_system_id`, `data_product_name` or `data_product_id`. Optional `asset_type` selects a type **code**, such as `table` or `column`. Names match literal substrings; `%` and `_` are literal characters, not user-supplied wildcards. Supplied filters intersect, including name/ID pairs. Matching several products or sources returns their distinct matching Assets; the tool does not choose the first name match. Missing IDs yield an empty search result.

```json
{
  "tool": "data_asset_search",
  "arguments": {
    "input": {
      "source_system_name": "Customer Analytics Unity Catalog",
      "asset_name": "accounts",
      "asset_type": "table",
      "limit": 10,
      "offset": 0
    }
  }
}
```

Each item returns the Asset ID, technical/display/qualified names, its recorded description as `definition` (or null), type, status, source, directly linked Data Product and product owner, explicit `data_owner_id`, effective `ownership`, catalogue timestamps and a detail link. Arbitrary Asset metadata and source credentials are excluded. Inherited ownership includes the source assignment Asset ID; conflicts remain explicit and are never reduced to a guessed owner. Product ownership is separate from Asset ownership.

Product filtering follows direct `data_product_asset` links only. It does not imply that a linked table's columns also belong to that product. Search includes the recorded Asset status, including missing or archived metadata, rather than asserting present availability.

Use a returned ID and `lineage_levels` with `data_asset_get_lineage`: tables support table/column views, columns support column views, and other types return an empty level list. Supported levels do not prove that dependencies are recorded. Search is paginated with `total` and `has_more`, with the configured default (normally 10) and maximum of 50. The native agent uses the same service, caps pages to its retrieval limit, preserves per-Asset details and page metadata, and registers only citations delivered within its context budget. Honour both pagination and `context_limit_reached` when assessing completeness.

### Bounded Product context

Asset search and direct reads always use the `bounded-v1` application projection.
Omitted `product_relationships` controls use the default page; null is rejected.
Supply controls to change the page size, continue, or omit the list.

```json
{
  "tool": "data_asset_get",
  "arguments": {
    "input": {
      "asset_id": 123,
      "product_relationships": {
        "version": "bounded-v1",
        "included": true,
        "offset": 0,
        "limit": 25
      }
    }
  }
}
```

The default relationship page contains at most 25 Products, with a maximum of
50 (or the configured smaller relationship ceiling). Search applies this page
independently to each returned Asset. Products owns the direct membership query:
authorization applies before SQL counting/ranking, only the selected relationship
page and one first reference are fetched, and ordering is ascending Product ID,
with a stable first reference. Parent containment never implies membership.

- `product_projection` is `bounded-v1`.
- `data_products_meta` reuses authorized-population metadata: `included`,
  `returned`, `total`, `complete`, `has_more`, `next_offset`, and the applied
  offset/limit. Omitted expansions have `included=false`, unknown totals and
  completeness; included empty populations have total zero and are complete at
  offset zero. A page after offset zero is not the whole population even when it
  is the last page. Filtering metadata never asserts that hidden records exist.
- Continue an individual Asset through `data_asset_get` using its `id` and
  `product_relationships.offset=data_products_meta.next_offset`, preserving the
  version/limit. Positions are live, not frozen snapshots or authorization:
  every request reauthenticates and reapplies current visibility. An unchanged
  dataset yields every permitted association once.
- The singular `data_product` remains the first readable Product in canonical
  Product-ID order, **not** the first item of the requested page. It remains
  available when the list is omitted or the offset is beyond the last membership.
- In `bounded-v1`, linked Product `definition` is null with
  `definition_included=false`, including the singular reference. The entire
  definition is deliberately omitted in SQL, regardless of length; no clipping
  or content-dependent prefix is returned.
  An explicitly authorized `data_product_get` can retrieve a chosen Product's
  full definition when needed; this requires its own existing grant/scope.
  The Asset's own definition and other canonical metadata remain unchanged, so
  this relationship projection is not a universal byte limit on Asset metadata.
- Text and structured MCP representations contain the same projection.
  Invocation receipts, URLs, Product ownership display and tool grants are unchanged.
  In particular, agent Asset search remains exact-domain scoped, whereas the
  existing explicit `data_asset_get` grant remains a global metadata read.

### Search Source systems

`source_system_search` requires `source_system_name` or `application_owner_name`,
with optional `limit` (default 10, maximum 50) and `offset`. Both filters intersect.
Names match literal substrings; `%` and `_` are escaped. Application owners match
their full display name or username. Duplicate names return all matching systems;
unassigned owners remain null. Inactive systems remain discoverable with their state.

```json
{"input": {"application_owner_name": "Ada Lovelace", "source_system_name": "CRM", "limit": 10}}
```

Results include source ID, code, name, type, description, environment, active state,
Application owner ID/display name, Asset count, timestamps and a detail-page URL.
Application ownership does not imply Asset or Data Product ownership. Counts include
all recorded Asset states and do not establish scan completeness. Connection settings,
credentials and arbitrary connector payloads are excluded. All signed-in catalogue
readers can use this tool under the existing Source systems read policy.

Pass a returned source ID to `data_asset_search` as `source_system_id`, then an actual
Asset ID and supported level to `data_asset_get_lineage`. Follow pagination and disambiguate
multiple matches using returned metadata.

### Manage existing agent credentials

The External agents inventory supports **Change expiry** for active tokens: set a
future local date/time or select Permanent. **Expire now** stops access immediately
using the server clock; **Revoke** stops access while retaining the revocation
record. Neither expired nor revoked tokens can be reactivated by editing expiry.
Generate a new credential when access is needed again. Status labels update while
Settings remains open.

**Delete entry** permanently removes an individual record and its credential,
including an active token, after confirmation. **Clean up inactive entries** removes
all expired and revoked entries after confirmation, preserving active temporary and
permanent credentials. Cleanup is manual; inactive entries remain available for
review until an administrator deletes them. These operations use the existing table
and require no additional schema migration.

The administrator API adds `PATCH /admin/external-agent-tokens/{id}` with an explicit
`expires_at` (future timezone-aware date/time or null),
`POST /admin/external-agent-tokens/{id}/expire`,
`DELETE /admin/external-agent-tokens/{id}/entry`, and
`DELETE /admin/external-agent-tokens/inactive` (returns the remaining inventory).
The original `DELETE /admin/external-agent-tokens/{id}` continues to mean revoke.
Every operation requires an administrator's browser session; MCP bearer credentials
cannot manage their own lifecycle. Deleted and inactive credentials are rejected on
the next tool invocation, without interrupting actions already running.

## Independent agent authority

Apply the complete current PostgreSQL migration head with `uv run alembic upgrade head`
from `server/` before release activation. Independent identity, authority and
invocation storage are included in `pg_0001_core_schema`. Administrators must
explicitly configure and enable independent agents before use; credentials do
not inherit issuer privileges. Legacy MySQL migration `0051_agent_authority`
backfilled existing credentials as disabled identities without domains or grants.
Its issuer-based downgrade is historical, not the current PostgreSQL recovery
procedure; use [deployment preflight and recovery](deployment.md).

Settings → External agents supports **Configure access**, independent
enablement and domain/role/tool changes, plus **Rotate token → Confirm rotation**.
Rotation preserves agent identity and grants while atomically revoking the previous
credential. Configuration changes apply on the next invocation; in-flight calls keep
the authority snapshot with which they started. Recent agent activity shows bounded,
content-free invocation receipts.

| Domain role | Shared policy capabilities |
| --- | --- |
| Reader | Read authorized metadata in the assigned domain. |
| Steward | Reader access plus existing exact-domain catalogue stewardship capabilities where an available tool supports them. |
| Lead Data Steward | Steward capabilities plus existing publication/roster capabilities where an available tool supports them. |

The independent-agent permission catalogue in `server/app/external_agents/permissions.py` excludes human-only issue read tools; registration alone grants no access. Access-request
prepare and submit retain separate explicit grants on the same tool. Selecting a role does not
introduce new editing tools, grant platform administration or change personal approval ownership.
Tool annotations are descriptive; enforcement happens server-side on every invocation.

Agent query restrictions apply in SQL before counts, pagination, lazy/eager loading,
and relationship expansion. Except for the explicitly granted global metadata reads listed in `GLOBAL_READ_TOOLS`, assignment is exact-domain with no automatic child-domain
inheritance. Public glossaries are readable inside that domain; private-glossary
ownership exceptions remain human-only. Data Products and Use Cases use their own
domain; Business Terms use their glossary’s domain.

Technical Assets are authorized by direct Data Product membership in the domain,
then through outgoing `contains` relationships to unassigned descendants. An explicit
product link in another domain stops inheritance. Unlinked Assets and containment
ancestors outside this membership are unavailable to scoped operations. SQL recursive
scope construction has no fixed 10,000-Asset cutoff. Scoped Source systems are discoverable only if they have visible Assets;
returned `asset_count` includes only visible Assets. Cross-domain nodes and edges are
excluded, and lineage/relationship responses identify `scope_limited=true` and the
`scope_domain_id`; a scoped graph never establishes enterprise-wide completeness.

New administrator APIs (browser sessions only):

- `GET /admin/external-agents`: stable registrations, including those without credentials; token prefixes and lifetime metadata only.
- `POST /admin/external-agents`: register identity and explicit authority without issuing a credential.
- `PUT /admin/external-agents/{id}`: configure the stable identity; never fills in prerequisites automatically.
- `POST /admin/external-agents/{id}/tokens`: issue a credential with an optional future expiry, shown once.
- `DELETE /admin/external-agents/{id}`: archive and disable identity without erasing its audit attribution.
- `GET /admin/external-agent-tokens/tools`: supported tools and unavailable actions.
- `PUT /admin/external-agent-tokens/{id}/configuration`: name, description, required domain,
  role, enabled state and explicit permissions.
- `POST /admin/external-agent-tokens/{id}/rotate`: replacement credential shown once.
- `GET /admin/external-agent-tokens/audit?agent_id=...`: latest 100 invocation receipts.

### Registration, catalogue and generated reference

In **Settings → External agents**, enter a name, description, accountable Data Domain,
domain role and enabled state, then select explicit permissions and register the agent.
Every role starts with zero grants. Use **Generate credential** on the saved identity
to choose a temporary or permanent token. Configuration, rotation, revocation and expiry
continue to resolve that same identity; the existing token endpoints remain compatible.
No database migration or grant rewrite is needed for this registration flow.

The selector groups grants by business area and labels Read, Write and Publish separately.
Publishing Data Quality execution results is classified as Publish, retaining the existing
`data_quality.ingest` identifier and HTTP ingestion boundary. It is not an MCP tool.
Analytical capability grants are prerequisites, also not tool names. Missing role or grant
prerequisites are explained without selecting them. Existing grants are retained exactly;
newly registered tools remain unavailable until explicitly reviewed and allow-listed.

**Developer portal → MCP reference** reads `GET /developer/mcp-reference`, a public,
credential-free JSON description generated from the live MCP tool registry, its input/output
JSON Schemas and reviewed access facts. Export produces the same reference. Each tool shows
supported callers, exact grants and prerequisites, roles, domain policy, confirmation and
human approval requirements. The portal also shows the Python connection example,
schema-provided `structuredContent` examples, continuation fields for paginated
reads and links to the registered tools in each workflow. Authenticated `tools/list`
describes credentials' current discovery surface and execution rechecks authority.

`external_agents/access_policy.py` supplies the reviewed access facts shared by Settings,
the generated reference and MCP discovery metadata. These facts document existing checks;
they do not authorize a call. Explicit global reads can include private metadata and remain
distinct from assigned-domain graph/search operations. Product draft creation still requires
the existing publication and owner-nomination grants and Lead Data Steward role; owner
acknowledgement remains human-only. This foundation does not change those workflows or
the protocol lookup and execution-error distinction described above.

`app.authorization.authentication` resolves either caller kind and supplies a reusable
`CurrentPrincipal` dependency for interfaces deliberately supporting both. Existing
human-only REST endpoints retain `CurrentUser`; agent credentials do not become a
second way into browser administration. Employee delegation and enterprise OAuth
are separate future authentication integrations, not inferred from token metadata.

Configuration screenshots: [domain and role settings](screenshots/agent-authority-settings.png),
[explicit tool permissions](screenshots/agent-authority-tools.png).

## Shared MCP usage logging

Migration `0055_mcp_invocation_log` renames the existing agent-only audit table to
`mcp_invocation`, preserving its history. Apply it through `uv run alembic upgrade head`.
Every authenticated HTTP MCP call records its UTC invocation timestamp (`created_at`),
`tool_name`, `caller_kind`, and either `agent_id`/`agent_name` or `username`/`email`.
Caller names and emails are snapshots at invocation time and survive profile changes
or user deletion. The table also retains action, outcome, status, duration and correlation
reference. The frontend's native tools log their shared MCP/domain capability calls
(product/details, related entities, source systems, assets, lineage and access-request
preparation) through the same receipt writer. Hybrid semantic retrieval is a separate
service and is not an MCP invocation.

Receipts use a separate transaction, including for denied or failed authenticated calls.
Migration `0057_mcp_receipt_snapshots` makes agent, credential and domain IDs historical
snapshots without foreign keys to live records. Deleting those records during or after
a call cannot reject its receipt or clear its captured IDs. Existing receipt values are
preserved; IDs previously cleared by deletion cannot be recovered by this migration.
Rollback refuses to restore foreign keys when receipts refer to deleted records, so
historical attribution is never erased to make an older schema fit.
Unverified requests cannot supply a trusted caller identity and create no receipt.
No prompts, tool arguments, response contents or tokens are recorded. Existing
administrator Settings activity continues to show agent receipts only. No user-profile
or user-editing UI is changed. Downgrading refuses to discard recorded user receipts.

## Global discovery: `data_management_search`

This read-only MCP tool searches Data Products (`data_product`), Use Cases (`use_case`),
Domains (`domain`), Data Assets (`data_asset`), Users (`user`), Glossaries (`glossary`)
and Business Terms (`business_term`), plus Critical Data Elements (`critical_data_element`). Authenticated users and explicitly granted agents
can discover summaries across **all domains**, independent of domain assignments or
stewardship roles. This includes private-glossary metadata summaries. Existing detail,
lineage and write authorization stays unchanged; discovery is not permission to open
or edit a matched record. User results contain display names and usernames, not
passwords, sessions, tokens or identity-provider credentials. Asset connection secrets
and raw metadata JSON are excluded. CDE results retain their stricter designation-domain
and Business Term visibility rules for independent agents, including in this general
tool. Human callers always retain private-glossary visibility restrictions.

Inputs are `query` (required, nonblank, at most 255 characters under default settings),
optional `entity_types` (one or more of the eight codes), optional positive `domain_ids`,
`limit` (default 10, maximum 50) and `offset` (0–500). Domain filters deliberately
narrow a query; they are never inferred from the caller's domain. A domain filter
omits Asset results because the catalogue Asset projection has no direct Domain field.

The existing index provides semantic plus keyword evidence for Products, Use Cases
and Business Terms. CDEs, Domains, Assets, Users and Glossaries use current PostgreSQL keyword
matching, including query-word matches. Results disclose `semantic_entity_types`,
`keyword_entity_types`, `matched_sources`, `degraded` and `warnings`; unavailable semantic
infrastructure returns clearly marked keyword-only results. Vector hits are reloaded
from PostgreSQL, so nonexistent/deleted vector identities never become returned records.
Two bounded streams are combined with reciprocal rank fusion and deduplicated by
entity type and ID. Indexed results use current canonical names and definitions.

The tool scans for at most 100 matches per entity type and adds at most 50 hybrid
results. `has_more` describes the retained candidate window, not the entire database;
`candidate_limit_reached` means callers should narrow their query. Responses also
include `offset`, `limit`, `returned`, `candidates_considered` and `scope: all_domains`.

Administrators enable **Search marketplace** under **Settings →
External agents → Allowed tools and actions**. The new grant is unchecked by default;
existing tokens do not acquire it automatically. Settings explains the global
discovery exception alongside the existing domain-bound capabilities. Calls use the
shared MCP authentication and invocation audit trail. No database migration is needed.
The built-in chat retains its separate native `data_management_search` retrieval contract.

```json
{
  "tool": "data_management_search",
  "arguments": {
    "input": {
      "query": "customer retention",
      "entity_types": ["data_product", "use_case", "business_term", "data_asset"],
      "limit": 10
    }
  }
}
```

## Global direct metadata reads

`business_term_get`, `use_case_get`, `data_asset_get` and `source_system_get` accept
`input.business_term_id`, `input.use_case_id`, `input.asset_id` and
`input.source_system_id`, respectively. Each ID must be positive. Unknown input
fields are rejected; a missing record returns the standard not-found tool error.

These four read-only capabilities work across every domain, including private
glossaries and unlinked Assets, for authenticated users and explicitly granted agents.
Their scope does not depend on the assigned domain or stewardship role. They are
individually selectable in administrator Settings, default to denied for agents,
and use the shared caller audit trail. Business Term reads prefer the published
revision, otherwise the working revision, and return canonical names and definitions.
Asset reads preserve explicit/inherited/conflicting ownership; Application ownership
remains separate on Source systems. Raw connector metadata, connection settings,
passwords and tokens are not part of their response contracts. No migration is needed.

This extends the global exception described above: an explicitly granted direct
metadata read can open a discovered ID. Existing `data_product_get`, other search
tools, graph/lineage tools and writes retain their existing policies. These four
tools do not create contracts, provision access, scan sources or edit records.

```json
{ "tool": "data_asset_get", "arguments": { "input": { "asset_id": 123 } } }
```

![Global metadata capabilities in MCP Settings](screenshots/mcp-global-metadata-tools-desktop.png)

## Governance gap discovery: `data_management_list_governance_gaps`

This read-only tool checks stored metadata across **all domains**, including private
glossaries and unlinked Assets. It requires authentication and an explicit agent
grant, but does not restrict discovery to the agent's assigned domain or role.
Administrators enable **Find governance gaps** alongside the other tool permissions
in **Settings → External agents**. The new grant defaults to denied.

Supported `entity_types`: `data_product`, `use_case`, `domain`, `data_asset`,
`glossary`, `business_term`, `source_system`. Users have no description/ownership
metadata fields and are not checked. All lifecycle states are included; Business
Terms use current stable identities and their published revision, otherwise the
working revision, with legacy projections as fallback.

The initial `gap_types` are explicitly defined:

- `missing_description`: description or definition is null, empty or whitespace-only
  (including tabs and newlines). This checks stored text, not prose quality: nonempty
  markup is not classified as blank. Applies to all seven supported entity types.
- `missing_owner`: an Asset has no explicit Data Owner and no inherited assignment
  reachable through `contains`, or a Source system has no Application owner. Required
  owner fields on Products, Use Cases, Domains, Glossaries and Terms cannot be missing
  under the existing database constraints and are not flagged. Conflicting inherited
  assignments are not classified as absence. Disabling an owner does not remove ownership.

No query is needed for an inventory check. Optional `query` filters the displayed
record name by literal, case-insensitive substring; wildcard characters are escaped.
Optional `entity_types` and `gap_types` choose checks; omitted lists mean all supported
values. Empty/unknown selections and caller-supplied authority fields are rejected.
`limit` defaults to 10 (maximum 50 under default settings); `offset` is 0–10,000.
Narrow checks by type/name when a larger inventory exceeds that bounded paging range.

Checks run before counting/paging. A record matching either selected check appears
once, with both gaps listed when applicable. Responses include safe identities,
domain context where directly represented, catalogue links, missing fields, fixed
explanations, rule definitions and standard `pagination` (`total`, `returned`,
`offset`, `limit`, `has_more`). Ordering is stable by entity type then ID. Asset
ownership uses cycle-safe recursive containment reachability; a literal name filter
also narrows traversal roots. Count and page SQL each have a four-second PostgreSQL
execution limit. A query that cannot finish returns the standard tool-unavailable
error; an incomplete check is never presented as a complete clean result.

The tool does not repair records, change ownership, scan sources or assign quality
scores. It excludes credentials, source connection settings and raw connector
payloads. Calls use shared authentication, explicit grants and MCP invocation logging.
No database migration is required. Existing detail, lineage and write permissions
are unchanged.

```json
{
  "tool": "data_management_list_governance_gaps",
  "arguments": {
    "input": {
      "entity_types": ["data_product", "data_asset", "source_system"],
      "gap_types": ["missing_description", "missing_owner"],
      "limit": 25,
      "offset": 0
    }
  }
}
```

![Governance gap discovery capabilities in MCP Settings](screenshots/mcp-governance-gaps-desktop.png)

## Own access-request status: `data_product_list_access_requests`

This read-only tool lists **submitted** Data Use Contracts belonging to the authenticated caller, or retrieves one using `contract_id`. It uses shared authentication and invocation logging. Browser sessions identify the user; an explicit `Authorization: Bearer <token>` identifies the independent agent and takes precedence over a browser cookie. No argument can specify a requester, agent, user, role or domain.

```json
{
  "tool": "data_product_list_access_requests",
  "arguments": { "input": { "contract_id": 42 } }
}
```

Omit `contract_id` to list requests. Optional `status` accepts `proposed`, `approved`, `rejected` or `implemented`; `limit` defaults to 10 (maximum 50), and `offset` defaults to 0 (maximum 10000). Results include `items`, requester-scoped `total`, `limit`, `offset`, `has_more`, `scope: "own_requests"` and `warnings`. Each item includes the DUC reference and link, purpose and dates, current status, approval totals, and product approval owners, decisions, comments, timestamps and administrator-override attribution. `access_provisioned: false` means this workflow does not provision source access. Prepared, unsubmitted reviews are excluded; use their existing review URL.

Ownership is applied before lookup, counts and pagination. Administrators, domain stewards and approval owners receive only requests they submitted themselves. An absent or another caller’s contract yields the same sanitized not-found response. Domain assignment does not filter the caller’s own history or confer access to anyone else’s history.

Independent agents see only contracts attributed to their own stable agent ID, including current owner decisions. Human requester IDs and equal numeric agent IDs never overlap. The credential issuer’s history is never included. Migration `0072_agent_access_requests` adds independent requester attribution and separately keyed reviews; apply it before enabling the request action grants.

The `data_product_list_access_requests` grant is separately selectable in **Administrator Settings → External agents → Allowed tools and actions**, unchecked by default. It is a caller-scoped read permission, separate from global metadata discovery and domain-scoped reads. Missing grants are denied before the tool runs. It never approves, rejects, submits, edits or provisions a request.

The built-in assistant also registers `data_product_list_access_requests`, reusing this requester-only service and invocation logging. Its trusted conversation user supplies identity; model arguments cannot change it. Existing tool-call and context budgets apply, and oversized receipts require a smaller page instead of truncating decisions.

![Access-request status capability in MCP Settings](screenshots/mcp-access-status-desktop.png)

## Administrator MCP log

For a screenshot and a step-by-step walkthrough of the Settings dialog, see
[Administrator Settings](administrator-settings.md#view-and-filter-the-mcp-log).

Open the profile menu → **Settings → MCP log** to browse the shared `mcp_invocation`
table for external-agent and signed-in user tool calls. Entries appear newest
first, ordered by invocation timestamp and receipt ID descending, with 100 entries
per page. Filter by outcome (Succeeded, Denied or Failed), caller type, username,
email, agent name or exact Agent ID, and tool name. Filters combine before totals
and pagination. Expand **View call details** for the correlation reference,
receipt ID and recorded Domain ID. Results show HTTP status and duration.

`GET /admin/mcp-log` requires an administrator browser session; MCP bearer tokens
cannot access it. It returns `items`, filtered `total`, `offset` and `limit`, with
`Cache-Control: no-store`. Query parameters are `offset >= 0`, `1 <= limit <= 100`
(default 100), optional `outcome=succeeded|denied|failed`, `caller_kind=user|agent`,
`actor_search` (maximum 255 characters) and `tool_search` (maximum 100 characters).
Text matching is case-insensitive and treats SQL wildcard characters literally.
Timestamps have an explicit UTC offset; the view displays the browser timezone.

Caller names and emails are the stored invocation snapshots, preserving original
attribution after profile changes. Prompts, arguments, credential secrets and tool
results are excluded. Viewing history creates no additional invocation receipt.
The existing agent-only `/admin/external-agent-tokens/audit` feed remains available.
This view reuses the existing logging table and requires no schema change.

### Search Critical Data Elements: `cde_search`

The read-only MCP tool reuses shared catalogue CDE search. It accepts required
`query`, optional `domain_ids`, `owner_ids`, `statuses` (`PROPOSED`, `APPROVED`,
`RETIRED`), `limit` and `offset`. It matches the current Business Term name and
definition, designation justification and business impact. Its envelope contains
`query`, `items`, authoritative `pagination` and `filters_applied`. Items include
the stable CDE ID, Business Term name, scope, designation domain, criticality,
status, justification, optional owner, update timestamp and a CDE detail URL.

Human MCP callers retain Business Term read visibility and may discover readable
enterprise and domain designations. Independent external agents require an
explicit `cde_search` grant and see only CDEs in their assigned
designation domain whose Business Terms are readable under the existing domain
and public-glossary rules. A readable Term never grants access to another domain's
CDE designation. Enterprise CDEs are outside this domain-scoped grant. Archived
Terms and inaccessible private Terms are excluded before counting and pagination.
No CDE edits or lifecycle operations are exposed.

In **Settings → External agents**, the server-owned Allowed tools catalogue lists
**Search critical data elements**, unchecked by default for new and existing
configurations. Granting it does not enable `data_management_search` or another tool.
Existing credentials keep their current explicit grants until an administrator
changes the configuration. Standard authentication, safe transport validation,
invocation logging and grant checks apply.

Example `tools/call` on the existing Streamable HTTP `/mcp` endpoint:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "cde_search",
    "arguments": {
      "input": {
        "query": "customer",
        "statuses": ["APPROVED"],
        "limit": 10,
        "offset": 0
      }
    }
  }
}
```

The caller first initializes its MCP session and supplies its normal authenticated
cookie or bearer credential; credentials are not part of tool arguments. The
built-in chat tool set remains separate from the MCP registry, as described above.

## Agent execution reliability

MCP registrations and the native conversational tool set are distinct; the offline MCP evaluation bridge adds no production native tools.

## Canonical tool identities

Marketplace exposes one public name per capability using
`subject_action[_qualifier]`. Use the names returned by `tools/list` for tool
calls and agent grants. Native registration, invocation receipts and analysis
selectors use the same public identities. Configure the exact tool/action grants
from current discovery when an integration changes. The
[tool handbook](../server/app/mcp/tools/README.md) lists the supported operations.

From `server/`, run `uv run python -m app.mcp.catalog_export` to export the
registered inventory, wire contracts and dependencies. Output goes to
`test-results/mcp-catalog/` by default. See [Tool errors](#tool-error-contract) for
unknown names and the SDK's error-channel behavior.

## Create a Data Issue (`data_issue_create`)

`data_issue_create` is one explicitly authorized mutation in the **Data Issues** subject and **Issues & workflows** settings category. Its name follows `subject_action`, alongside `data_issue_get` and `use_case_create`; no legacy alias is introduced. It calls the same `data_issues.service.report_issue` intake as `POST /data-issues`, without an internal HTTP call. It is not added automatically to the browser assistant's read-only investigation tools or to existing external-agent grants.

### Contract and existing intake semantics

The `input` object extends the existing `IssueCreate` contract with required `confirmed: true` and a UUID `request_key`. Required business fields are `title`, `description`, and positive `data_domain_id`. Existing optional fields remain available: `expected_state`, `business_impact`, `category`, `severity`, `priority`, `suggested_assignee_id`, `evidence_url`, `acceptance_criteria`, `target_at`, and up to 25 `subjects`.

- Category is `QUALITY`, `COVERAGE`, `SEMANTICS`, `GOVERNANCE`, `PRODUCT_CONTRACT`, `ACCESS`, or omitted/null for unclassified intake. Severity and priority are `low`, `medium`, `high`, `critical`; both default to `medium`. Subclassifications belong to triage, not this intake operation.
- Every subject uses the existing `SubjectWrite`: `subject_type`, positive `subject_id`, and role `PRIMARY`, `AFFECTED`, or `ROOT_CAUSE` (default `AFFECTED`). Resolve stable identities first; ask for clarification if an entity or routing domain is ambiguous. Never guess a subject or substitute a name for its ID.
- **Application consistency takes precedence over the illustrative creation prompt:** existing intake deliberately permits no subjects or no Primary, and at most one Primary. Planning later requires exactly one Primary. Existing subject constraints distinguish `(type, ID, role)` triples and allow the same entity in different roles; duplicate triples and multiple Primaries are rejected. This tool preserves those API/database rules rather than imposing MCP-only cardinality restrictions.
- The required issue-level `data_domain_id` is accountability. A Domain subject is a separate relationship, never a replacement for accountability. Existing routing still requires a primary Product's own domain, or a primary Asset's Source System domain when assigned. Other human-authorized subjects may cross domains. Source System and Application Domain affected links may be added by the existing Asset intake service.
- `suggested_assignee_id` suggests an enabled, eligible Product/Data Domain responsibility holder. It **does not assign accountable ownership**; the existing lifecycle confirms that later. Omission leaves the issue unassigned. `assignee_id`, caller-selected reporter, status and unknown fields are rejected.
- Successful intake uses the persisted `NEW` status, existing `MANUAL` origin, activity event, immutable revision and shared audit trail. The response contains `data_issue_id`, persisted `issue: IssueDetail`, a relative `/#data-issues/{id}` URL, `request_key` and limitations. A human with current issue-read authority can use the returned `data_issue_id` with `data_issue_get`.

### Verified ORM relationship map

`DataIssue.data_domain_id → domain.id` is the mandatory accountable many-to-one relationship. `DataIssue → DataIssueSubject` is one-to-many through `issue_id`; each subject must set exactly one nullable target FK. The target alternatives are:

| Subject type | Subject FK | Referenced entity |
| --- | --- | --- |
| `asset` | `asset_id` | Data Asset |
| `data_product` | `data_product_id` | Data Product |
| `business_term` | `business_term_id` | Business Term |
| `glossary` | `glossary_id` | Glossary |
| `data_domain` | `data_domain_id` | Data Domain (subject only) |
| `application_domain` | `application_domain_id` | Application Domain |
| `source_system` | `source_system_id` | Source System |
| `use_case` | `use_case_id` | Use Case |
| `data_use_contract` | `data_use_contract_id` | Data Use Contract |

The one-target check, per-role/type target unique constraints, generated unique Primary key, subject FKs and issue/revision/event mappings were inspected in `data_issues/model.py` and the existing Data Issue persistence/reporting/revision migrations. Business routing also follows `Asset.source_system_id → SourceSystem.data_domain_id/application_domain_id` and `DataProduct.domain_id`. Agent Contract scope follows its existing `use_case_id → UseCase.domain_id` relationship; an accessible Contract never establishes access to arbitrary related Product/Asset identities. No relationship or mapping backfill is introduced.

### Security and atomicity

Human reporting retains the API's enabled-user rules and private Glossary/Term checks. Independent agents additionally need the explicit `data_issue_create` grant, Steward or Lead Data Steward role, the exact assigned accountable domain, and existing scoped resource visibility. Public Glossary/Term access, Product/Asset/Use Case/Source System domain membership and explicit Application Domain/Contract subject checks apply independently. Missing and inaccessible subjects share safe denial responses. New grants are unchecked by default, advertised as ACTION, and included in category bulk-mutation review.

An agent's issuer is never the reporter. For agent intake the human `reporter_id` remains null; existing timeline/revision `actor_kind`, `actor_id`, `actor_name` and shared audit receipts preserve the independent agent identity. Existing governance participants can manage the issue. Creation grants no agent issue search/read, assignment, transition, verification, or historical-conversation access.

The shared service owns one transaction containing the issue, subject links, optional evidence URL, creation event, immutable revision and audit receipts. Validation or persistence failure rolls back that transaction. MCP uses the established authenticated transport, explicit allowlist, safe validation middleware and content-free invocation auditing. Invalid input, concealed authorization/not-found, conflict and unavailable outcomes use the existing typed navigation error JSON in MCP `isError` responses; rejected values and database details are not echoed.

### Retry safety and rollout

Use one UUID `request_key` per explicitly reviewed creation. Identical completed retries by the same stable caller return the same issue ID, projecting currently authorized persisted facts. Different normalized input under that key returns a conflict. Subject order is normalized; different roles or business fields change the request fingerprint. Another caller cannot discover or reuse the original caller's result. Every replay rechecks current caller authority, issue visibility and subjects; revoked grants, changed domain and private subjects prevent disclosure. An agent replay after a later issue revision returns a conflict rather than revealing later human remediation history; the original issue is retained, and the same key cannot create a duplicate. A currently authorized human issue reader can inspect the changed issue. There is no automatic retry with a fresh key.

The existing immutable `CREATED` event stores only hashes of the key and normalized request. A transaction-held lock on the stable User/ExternalAgent row serializes same-caller retries across credentials and worker processes before the canonical receipt is read in PostgreSQL. Rollback creates neither a retry receipt nor an issue. This provides duplicate prevention for identical keys, not an unlimited exactly-once guarantee across fresh keys, administrative history deletion or external side effects.

Migration `0095_issue_creation_retry` adds only `ix_data_issue_event_actor(actor_kind, actor_id, event_type)`, bounding the locking receipt lookup to caller history. Apply repository migrations before rollout. Its downgrade removes only the index, preserving issues, events and retry hashes. The index adds ordinary event-insert/storage overhead; no production migration was executed. No new issue table or competing provenance/idempotency store is introduced.

Example, after the caller has resolved and authorized the actual IDs:

```json
{
  "input": {
    "title": "Missing customer identifiers",
    "description": "The reviewed reconciliation found missing identifiers.",
    "data_domain_id": 12,
    "category": "QUALITY",
    "severity": "high",
    "subjects": [
      {"subject_type": "data_product", "subject_id": 7, "role": "PRIMARY"},
      {"subject_type": "asset", "subject_id": 4255, "role": "AFFECTED"},
      {"subject_type": "source_system", "subject_id": 32, "role": "ROOT_CAUSE"}
    ],
    "confirmed": true,
    "request_key": "11111111-1111-4111-8111-111111111111"
  }
}
```

The illustrative Product must belong to accountable domain 12 under existing routing; supplied IDs are not assumed to exist. A normal workflow resolves ambiguity, collects title/description/category/severity/domain and reviewed subject roles, obtains explicit creation intent, creates once, and reports the returned persisted ID/link. A timeout reuses that key and payload. No issue is created merely because an analytical tool found a concern.

## Add a Data Issue comment (`data_issue_add_comment`)

This external MCP action posts a comment or threaded reply through the shared comment service. The built-in Marketplace Assistant can read authorized issue details and draft comment text in chat. To post a comment or reply as a person, review the text and use the Data Issue comment form.

### Trusted authors and shared persistence

- A person who posts from the Data Issue page remains the author. The existing `comments.author_id → users.id` relationship is populated, `author_agent_id` is null, and the first/last name (then existing display-name/username fallback) is returned.
- An independent bearer-authenticated agent uses `comments.author_agent_id → external_agent.id`; `author_id` is null. Its configured name is returned. No synthetic User, issuer attribution, caller-selected identity or new Agent entity is involved. Existing bearer-versus-cookie precedence remains authoritative.
- Both author FKs use `ON DELETE RESTRICT`. Disabling an agent or revoking its token/grants does not remove its comments. The configured name can change while its stable agent ID remains the author; shared audit receipts retain acting-principal attribution. There is no agent hard-delete endpoint; the new FK also prevents attribution loss through physical deletion.
- Current PostgreSQL comment authorship storage and `ck_comments_one_author` are included in `pg_0002_catalogue_schema`; apply the complete source migration head before release activation. The ORM protects immutable author/target/parent identities. Historical MySQL migration **`0096_comment_agent_authorship`**, following `0095_issue_creation_retry`, made the human author nullable and added the agent FK/index. Its preflight and restricted downgrade preserved historical human attribution; that history is not a PostgreSQL rollback procedure.
- Private `creation_key_hash`/`creation_payload_hash` columns and per-User/per-agent unique constraints provide durable retry identity on the existing comment row. They are not response fields or a parallel evidence store. Their pair-nullability check rejects incomplete retry metadata.

The existing polymorphic `entity_type/entity_id` identifies the Data Issue; its access is checked in the service, not inferred from an FK. `parent_id → comments.id` preserves the shared reply hierarchy. The shared projection now outer-joins both author types in the same bounded query, retaining masked tombstones and immediate reply counts without per-comment author queries. Other commentable entities keep their existing user workflows. No separate Data Issue or AI-comment table was created.

### Input and output

External MCP accepts `input` with:

| Field | Contract |
| --- | --- |
| `data_issue_id` | Required positive existing issue ID; obtain from authorized issue discovery or an exact user-provided identity. |
| `body` | Required visible plain text, 1–5000 characters, using existing Unicode/control-character rules. |
| `parent_id` | Optional positive comment ID for a reply; must belong to this issue and not be deleted. Existing cycle checks and unlimited storage depth/limited visual indentation are preserved. |
| `confirmed` | Required `true`: explicit instruction to post this persistent statement. |
| `request_key` | Required caller-owned UUID; reuse only for this exact operation after uncertain completion. |

Author IDs/names, target entity type and arbitrary extra fields are rejected. Natural-language ambiguity must be resolved before posting. Returned fields are `data_issue_id`, the persisted shared `CommentResponse`, and a relative issue `url`. The comment includes ID, issue entity identity, persisted body, parent, UTC timestamps and normalized `author: {type: user|agent, id, display_name}`. Legacy `author_id` and `author_name` remain; agent comments have a null legacy human ID and an additive `author_agent_id`. New clients should consume the normalized author. The optional normalized-author schema default accommodates old stored/test client projections; live service responses populate it.

```json
{
  "input": {
    "data_issue_id": 15,
    "body": "The investigation confirmed missing customer identifiers.",
    "parent_id": null,
    "confirmed": true,
    "request_key": "11111111-1111-4111-8111-111111111111"
  }
}
```

### Authorization, intent and edits

User comments retain the authoritative Data Issue participation/domain-role/private-subject policy and existing author-edit/moderator-delete rules. An External Agent additionally needs the independently enabled `data_issue_add_comment` grant, current enabled identity, Steward/Lead Data Steward role, exact accountable assigned domain, and readable/scope-authorized subjects throughout the issue. Independent Issue reads and progress use their own [integration grants](#issue-integration-for-independent-agents). Comment editing remains part of the human workflow. A human issuer/configurer cannot edit an agent's comment, and overlapping numeric User/Agent IDs never imply ownership.

Existing comment edit/delete APIs remain user-authenticated. Authors may edit their own human comments; existing issue moderators may soft-delete either author type. The original author is retained independently of a later editor/moderator. No agent edit/delete tool was added. The frontend uses the existing initials avatar, normalized name and a small **AI Agent** badge only for independent authors. Its tooltip explicitly does not endorse the statement. Body/name bindings remain escaped text; no `v-html` is introduced.

### Transactions, retries, evidence and errors

The shared creation service owns one transaction covering comment persistence and required audit writes. Parent checks, author projection or audit failures roll back the posted row. Existing issue and comment locks preserve reply/moderation ordering. Stable caller-row locks and unique fingerprint constraints serialize same-key retries across worker processes/credential rotation; canonical locking rereads resolve the committed winner rather than relying on authentication-time ORM state. Different content, issue or parent under a used key conflicts. Distinct keys permit legitimately identical statements. A replay is reauthorized and returns the current masked/versioned comment; it never restores edited or deleted text.

Historical built-in chat receipts for comments still recheck issue access and whether the saved comment has changed or been deleted before replay. Standalone external MCP has no browser-conversation requirement.

Validation, concealed authorization/not-found, conflicts and unexpected failures use the existing safe typed MCP error boundary. Rejected values, hidden issue identities and internal diagnostics are not echoed. Comment activity uses the shared audit trail, identifying `user` or `agent` and its actual stable ID; invocation auditing records success/denial without raw comment content. Explicit author/type links and retry keys are not evidence that a reported check actually failed.

## Register an agent-owned Data Quality Check

In **Settings → External agents**, enable **Create Data Quality Check**
(`data_quality_create_check`) for the agent. The write grant starts disabled.
The tool uses the [application Check registration contract](application-data-quality-api.md#register-a-check)
with an additional `confirmed: true` field for explicit caller intent.

```json
{"jsonrpc":"2.0","id":41,"method":"tools/call","params":{"name":"data_quality_create_check","arguments":{"input":{"asset_id":123,"external_check_id":"account-id-required","name":"Account identifier is required","check_type":"completeness","confirmed":true}}}}
```

The target Asset must be active or deprecated and currently belong to the
agent's exact effective Data Domain. The server assigns the producer as
`external_agent` and binds it to the registered agent identity. An identical
retry on the same Asset returns the same `check_id` with `created: false`.
A changed definition for that identity returns a conflict. Other agents and
applications have independent producer identities even on the same Asset.

With the separate `data_quality_get_check_history` grant, pass the receipt's
`check_id` as `data_quality_check_id`. The agent can read its own Check while
the Asset remains eligible in its Data Domain, including without a Data Product
link. General Asset and Check discovery continues to use its catalogue scope.
Registration saves the Check definition. HTTP Result ingestion requires its
separate grant and checks ownership of agent-created Checks.

## Asset Data Quality evidence (`data_quality_get_asset`)

This read-only capability explains one exact Asset's quality position using existing checked calculations. It is available through external MCP and the common native assistant; it neither executes checks nor persists recalculated assessments. When this capability was introduced, the registered surface had **46 MCP tools: 42 reads and four mutations**, with **28 common native tools**. Existing public contracts and agent grants remain unchanged; the new grant is default-deny. No alias or schema migration was introduced.

### Verified architecture and relationship map

| Relationship / capability | Existing authoritative implementation and meaning |
| --- | --- |
| Asset → Check → Result → Execution | `data_quality/model.py`: each Check targets one Asset; a Result belongs to one Check and Execution, unique per execution/check. A generated unique current marker selects the current Result; timestamp/ID ordering is used for history, not to replace that marker. |
| Asset → physical descendants | `data_quality/hierarchy.py`: active `contains` relationship plus metamodel type constraints; bounded, distinct traversal. Lineage is not containment; ancestor checks never cover children. |
| Asset / Product scoring | `data_quality/scoring.py`: weighted fresh completed pass/warn/fail outcomes, execution/freshness eligibility, critical override; Products aggregate linked Asset evidence. The new reader calls `read_asset_aggregate`, not a new scorer. |
| Stored daily history | `data_quality/service.py:read_quality_trend`: recorded direct-Asset assessment series; carry-forward points are not daily runs and do not reconstruct historical containment. |
| CDE → Term → explicitly mapped Asset | `critical_data_elements/model.py`, `BusinessTermAssetMapping`, `eligible_mapping_pairs` and shared metric `_population`: approved-CDE configured coverage, with archived Assets excluded and partial/full coverage distinct. Product-derived coverage is a separate metric. |
| Issue → explicitly linked Asset | `DataIssueSubject.asset_id`, with `PRIMARY`, `AFFECTED`, `ROOT_CAUSE` roles. Existing `data_issues.service.list_issues` independently enforces lifecycle visibility, participants, domain roles and private subjects. Shared Product, Domain or Source membership is not an Asset Issue relationship. |
| Parent / Product / Source context | Recorded physical-parent references, `DataProductAsset` (its unique `asset_id` permits at most one owning Product per Asset), and `Asset.source_system_id → SourceSystem.data_domain_id`; only bounded, authorized labels/IDs are returned. Recorded parent links are not a quality-inheritance claim. |

The inspection found that `read_asset_summary`/`read_current_assessment` can write recalculated snapshots. This tool deliberately uses the existing read-only aggregate/scoring/history paths instead. Existing `data_asset_get`, `data_quality_list_checks`, `data_quality_get_check_history`, `data_issue_get`, Term mappings and shared metrics remain useful detailed follow-ups.

### Input and output

```json
{
  "asset_id": 4255,
  "history_days": 30,
  "include_history": true,
  "include_checks": true,
  "include_coverage": true,
  "include_issues": true,
  "offset": 0,
  "limit": 20
}
```

Resolve names first with `data_asset_search`; never guess an ID. `asset_id` is positive, `history_days` is 1–90, `offset` is nonnegative and MCP `limit` is 1–50. All inclusion flags default true. The native adapter uses the same contract with a five-record default/maximum to preserve conversation budgets. Extra fields are rejected; callers cannot request execution or supply authority. Inclusion flags control their named optional detail sections; core score/freshness coverage and compact governance context remain present.

The typed result contains:

- `asset`: identity, description, lifecycle, authorized Source/Domain context, and bounded parent/Product references.
- `quality`: the unchanged authoritative `DataQualityAssetAggregate`, including score, exact `rag_status`, execution timestamp, pass/warn/fail/error/missing counts, direct quality, descendant/contributor counts and a contributor page. `aggregation_type` is `direct` or `aggregated`; per-check provenance is `direct` or `descendant`.
- `policy`: the scorer's policy version, outcome scores, freshness default, minimum evidence coverage and unchanged RAG thresholds. Threshold constants are now shared between Python, SQL and this metadata; calculations and definition version did not change.
- `has_active_configuration`, `ever_observed`, `monitored`: distinguish configured active rules, any recorded scoped Result, and at least one active rule with fresh completed usable pass/warn/fail evidence. A good score does not establish complete monitoring.
- `coverage`: all configured versus active/direct/descendant checks, recorded-result/missing-current/stale counts and a bounded `assets_without_direct_checks` page (a container may still be monitored through descendants). Counts named `never_executed_checks` and state `never_executed` mean **no Result/Execution evidence is recorded for that Check**; the model has no independent Check-to-attempt link, so they cannot prove a rule never ran outside the recorded evidence.
- `checks`: failure/error-first current definitions and outcomes, raw recorded latest values/thresholds, execution references/status, critical flags, score eligibility and explicit evidence states. Inactive/deprecated checks remain visible but never affect score or critical overrides.
- `history`: SQL-paginated recorded Result/Execution observations in the requested UTC calendar-day window (including today), plus the requested Asset's stored direct daily trend. Total observations describe this selected window; pagination does not change current scoring. There is no backend direction classifier, so `trend_direction` is null rather than an invented improving/deteriorating label.
- `business_terms`, `critical_data_elements`: explicit mapped IDs/names, CDE lifecycle, approved-headline eligibility, this-Asset configuration and authoritative full/partial/unmapped/no-coverage classification where the entire mapping population is readable. This is not a new domain-wide headline or a substitute for `data_management_get_metric` and its numerator/denominator/definition contract.
- `issues`: independently readable, directly linked Issue headers with stable IDs, lifecycle/severity, timestamps and the requested Asset's relationship roles. Full Issue details remain in `data_issue_get`.
- `evidence`, `complete`, `content_complete`, `omitted_fields`, `limitations`: source identities, normalized selectors, UTC observation time, authorized completeness and explicit content omissions.

Every section window reports `availability`, authorized `total`, `returned`, `offset`, `limit`, `complete`, `has_more`, `next_offset` and actual follow-up guidance. Completeness is explicitly scoped to the authorized population; hidden records are not confirmed absence. `not_requested` and `restricted` have null totals rather than invented zero populations. The same offset pages independent sections; follow the desired section's offset with the original selectors. No opaque cursor or unsupported endpoint was invented.

### Scoring, evidence and authorization

Pass/warn/fail contribute the existing 100/50/0 outcome scores, weighted by the current active Check weights and eligible fresh completed results. Failed/cancelled execution and result errors remain errors; stale/incomplete/missing evidence remains unavailable. Zero is a real score and null is unavailable. The current backend RAG policy applies critical failure first, then unknown for no score or insufficient fresh evidence, then the unchanged 80/95 bands. A high score can therefore remain Red. The response identifies both the effective and direct calculation; descendant evidence is never described as direct checks on the container.

Human readers use current enabled-user catalogue access and independent Term/CDE/Issue visibility. External Agents require the new individual tool grant plus the existing assigned-domain Asset scope. Authorized analytical evidence is not removed simply because its Source Domain differs; inaccessible labels and Domain context are omitted under the existing scope policy. Related IDs do not grant access to another tool.

Independent Agents currently have no general Issue-read policy. Their Issue section is explicitly `restricted`, with no IDs/counts, regardless of unrelated issue-create/comment grants. Their CDE entries report only visible local mapping/configuration facts; whole-CDE classification is null and `full_mapping_population_authorized=false` because other mapped Assets may be inaccessible. No broader Issue or CDE permission was introduced.

Native execution receives the checked observation and its existing `navigation_observation` receipt from one capture. The established receipt-only API remains compatible; the new adapter does not reread a different quality snapshot when capturing provenance. Only safe selectors, source identities, completeness, the scorer definition/policy version and a fingerprint are stored; no second payload archive or evidence framework was added. Delivery/replay re-executes the same checked reader and rejects changed visibility/results, expired evidence and mismatched ownership/conversation. Existing TTL, receipt limits, citations, serialized execution and recovery remain in force. Standalone MCP calls return resource-specific observation references without browser-conversation coupling.

### Bounds and composability

The existing physical hierarchy bounds remain 10,000 Assets / 100 levels. The assembly rejects scopes above 5,000 configured checks instead of scoring a silently truncated population. Detail/history/relationship pages are limited in SQL; scoring still uses the complete permitted population. Provider fields above the existing 12,000-character/serialized-size limit are explicitly omitted; descriptions/labels are bounded and marked. A 256,000-byte response ceiling fails safely with a request to narrow the response. No new indexes or migrations were needed.

Validated navigation examples:

- Product/Term discovery → Asset ID → `data_quality_get_asset(asset_id)`.
- `checks.items[].check.id` → `data_quality_get_check_history(data_quality_check_id)`; `check.asset_id` identifies the actual direct/descendant owner.
- `coverage.assets_without_direct_checks.items[].id` → `data_asset_get(asset_id)` or another exact Asset-quality investigation.
- `business_terms.items[].id` → `business_term_get(business_term_id)` for explicit mappings; no Product-derived mapping inference.
- `issues.items[].data_issue_id` → `data_issue_get(data_issue_id)` for independently authorized details.

The [tool handbook](../server/app/mcp/tools/README.md) lists the registered tools. To generate the capability catalogue, wire contracts, and relationship reports from live registration, run `cd server && uv run python -m app.mcp.catalog_export`. The reports are written to `test-results/mcp-catalog/` by default.

## Data Product publication defaults and lifecycle

MCP `data_product_publish` and REST `POST /data-product-publications` use the
same validated publication service. Publication has a fixed `published` outcome; Marketplace `status` is not an accepted request field (including explicit `published`). ODPS
`status: active` describes the declaration's technical lifecycle separately.
Published requires successful declaration validation and atomic release storage.
Original YAML is retained exactly; generated UI declarations carry generated
provenance. Publication does not grant data access or approve consumer ODCS
Data use contracts.

For an explicit unpublished programmatic state, use
`data_product_create_publication_draft` (REST
`POST /data-product-publication-drafts`). It creates an unpublished Build proposal
and no formal release. Obtain the human owner's acknowledgement, validate again,
and publish through the shared operation. Passing Build to the publish operation
is a schema error, not draft creation.

REST `POST /data-products` also defaults to Published and requires valid selected
outputs and publication prerequisites. Its programmatic create/update bodies reject Marketplace `status`. Partial
`PUT /data-products/{id}` preserves the current lifecycle. Authenticated human UI adapters (`/data-products/ui-creations` and `/data-products/{id}/ui-updates`) retain the working lifecycle controls. After first publication,
pre-publication transitions are forbidden, including after Contained or Retired.
Published can advance to Contained/Retired, Contained to Retired, and Retired is
terminal. Read permissions continue to govern declaration history at every stage.

Subsequent publications follow existing patch/minor/major rules and retain
immutable prior declarations. Seeds call the same publication logic. See the
[publication API and UI contract](data-product-publication-ui.md#api-surfaces)
and [programmatic walkthrough](try-programmatic-publication.md).

Published Data Product memberships are retained permanently for that major.
`data_product_validate_publication` and `data_product_publish` reject declarations
that remove existing memberships with the safe, non-retryable conflict code
`published_product_asset_removal_forbidden` and the explanation that Data use
contracts may depend on them. New outputs remain subject to compatible minor-release
validation. A new major may use a different subset without removing predecessor
memberships. Containment or retirement creates no removal/reassignment exception.

### Standard REST creation and major proposals

Standard `POST /data-products` accepts optional `predecessor_id`, identifying a
major-version Product entry rather than a release. Independent creation keeps the
omitted-status Published default and validated declaration requirement. Selecting
a predecessor uses the existing explicit Build proposal workflow; status is server-controlled and is not accepted in this programmatic body. Fresh owner acknowledgement is required before publication.
Family/environment and immediate next major are derived by the shared service.
The response separates `proposed_version` from `current_published_version`.

Existing MCP/native declaration publication tools keep their current schemas and
trusted programmatic channel; no caller-supplied creation method is accepted.
They share successor eligibility and family locking with REST and UI proposals.
Duplicate immediate successors return `SUCCESSOR_EXISTS`, with an authorized
existing-successor link where available, rather than skipping a major. Exact
published-declaration retries still return their original receipt. No predecessor
certification, approval decisions, comments or consumer ODCS agreements are copied.
See [the full creation contract](data-product-publication-ui.md#standard-creation-with-a-predecessor).

## External Applications are publication API clients

Settings → External applications registers a separate, administrator-managed
publisher identity using the shared hashed-token lifecycle. Applications can use
only the explicitly supported Data Product publication REST workflow in their
accountable Data Domain. They cannot discover or invoke MCP tools, inherit an
issuer's browser session, or gain unrelated REST access by copying agent grants.
Existing External Agents keep their IDs, tokens, domains, roles and explicit grants.
Application publishers appear as `external_application` in immutable release actor
metadata; this attribution grants no MCP authority. See the [registration, token,
publication example and migration contract](external-applications.md).

## Optional Asset metadata during Product publication

`data_product_validate_publication` and `data_product_publish` use the shared programmatic declaration service. [Explicit mapped Asset descriptions](data-product-asset-descriptions.md) preserve on omission, set on text and clear on null/blank, with independent Asset metadata authorization and atomic publication. External agents' publication grants do not confer Asset metadata rights. Exact retries return the stored release without reapplying updates; human sessions need both responsibilities for new metadata writes.

## Use Case strategic assessments

Existing `use_case_get` and `use_case_search` outputs now include saved
`strategic_importance`, `strategic_drivers`, `strategic_justification`,
`strategic_assessed_at`, `strategic_assessed_by_user_id` and `strategic_assessed_by`.
Search also matches justification/driver labels and accepts controlled
`strategic_importances` and `strategic_drivers` filters (OR within each dimension,
AND across dimensions). `use_case_create` accepts optional strategy from an
otherwise authorized human editor; High/Critical require nonblank justification.
Assessment identity/time are derived on the server and cannot be supplied.
Independent agents retain ordinary creation but cannot make human strategic
assessments. These fields do not calculate or replace Business Value benefits.
See [the shared REST/MCP contract](use-case-strategy.md).
