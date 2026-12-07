# AI Term–Asset mapping backend

An **AI mapping analysis** proposes explicit Business Term–Asset mappings for one
Glossary and a selected Database or Table. Analysis never creates mappings. Each
proposal has a durable, independent pending/accepted/declined decision.

## Operation and configuration

Apply `cd server && uv run alembic upgrade head` through the normal migration
workflow. Start the API with `uv run uvicorn app.main:app --reload` for local
work. The API automatically starts and supervises a separate durable worker for
all three mapper queues: Business Terms to Assets, Business Layer Collections to
Logical Data Models, and Logical Data Models to Assets. No additional worker
terminal is needed, including on Azure App Service. Unexpected worker exits are
restarted with bounded backoff; API shutdown requests graceful worker termination
and forces termination after 30 seconds if necessary.

For an externally supervised worker, set `AI_MAPPING_WORKER_AUTOSTART=false` on
the API and run the worker from `server/`:

```sh
uv run python -m scripts.ai_mapping_worker
# Process at most one queued analysis (also recovers abandoned running analyses):
uv run python -m scripts.ai_mapping_worker --once
```

The worker reuses the synchronization worker's polling and graceful shutdown
loop, including `SYNC_WORKER_POLL_SECONDS` (default 10 seconds). Its lifecycle is
independent of `SYNC_WORKER_AUTOSTART`; disabling the metadata scan worker does
not disable mapping. The repository-root `npm run dev` relies on API supervision
instead of launching a duplicate mapper. If autostart is disabled without an
external worker, analyses remain queued and no provider calls occur. Invalid
`AI_MAPPING_WORKER_AUTOSTART` values stop API startup; supported values are
`true`, `false`, `1` and `0`, with missing or blank values defaulting to `true`.
Lifecycle logs use `event=ai_mapping_worker_started`, `ai_mapping_worker_exited`,
`ai_mapping_worker_start_failed` and `ai_mapping_worker_shutdown_timeout`;
polling logs identify `role=ai-mapping` separately from metadata synchronization.
The UI distinguishes waiting for a worker from generation and shows batch progress during generation.
Jobs survive API restarts. A PostgreSQL connection-scoped advisory lock allows
one mapper worker to call the provider at a time across processes, without a
long-running database transaction. Deploy against the same PostgreSQL database so
all processes share the advisory locks. A lost worker's running analysis is
finalized as failed/incomplete when the next worker acquires the lock. Previously
committed proposals and review decisions remain available. Recovery does not
repeat provider calls automatically; submit a new analysis to retry. No provider
payloads or metadata are logged by the mapper.

### Analysis admission

The three mapping types share PostgreSQL-backed capacity. Each requester can
have one queued or running analysis, and the worker can have up to three active
analyses in total. Repeating an authorized request for the same scope returns
the requester's active analysis. A different scope at the requester limit, or
a new request at shared capacity, returns HTTP 429 with `Retry-After`. Worker
completion, timeout processing, or clearing an analysis releases capacity.
Enqueue requests also share the existing expensive-request rate limit.

### Analysis deadlines

All three mapper types allow **60 seconds in the queue** and **20 seconds of
execution after a worker claim**. The execution clock includes context building,
all batches and provider retries; batch progress never resets it.
Migration `0140_mapping_deadlines` adds an internal `started_at` timestamp to
each analysis table. Existing running analyses use their last recorded update
as the migration baseline. Apply migrations before restarting the API/workers.

An expired analysis becomes `failed` if no batches completed, or `incomplete`
when committed partial results exist. `failure_code` is `queue_timeout` or
`execution_timeout`, with `completed_at` recorded. Previously committed proposals,
acceptances and declines remain available. No timed-out analysis is automatically
requeued, and late provider results cannot add proposals or overwrite the timeout.

Authorized status reads also persist expiry under a row lock, so polling ends
even when a worker is unavailable. The worker expires overdue queued work before
claiming a new analysis and checks execution deadlines at persistence boundaries.
Provider calls use cancellable async transport with the remaining execution
budget as an overall deadline, including SDK retry delays. This is separate from
the normal provider HTTP timeout and does not add a worker-process watchdog.
The UI shows the timeout reason, retains reviewable proposals and offers a new
explicit Analyze action.

Use existing generation settings, with no new dependencies:

- Public OpenAI: `OPENAI_API_KEY`, optional `OPENAI_MODEL`.
- Azure OpenAI: `MARKETPLACE_AGENT_PROVIDER=azure_openai`, `AZURE_OPENAI_API_KEY`,
  `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_MODEL`.
- Existing `MARKETPLACE_AGENT_ENABLED`, `MARKETPLACE_AGENT_TIMEOUT_SECONDS`,
  `MARKETPLACE_AGENT_MAX_RETRIES` and outbound TLS configuration apply.
- `MARKETPLACE_AGENT_MAX_CONTEXT_CHARACTERS` is used as a conservative UTF-8 byte
  ceiling per batch (default 20,000). JSON is ASCII-escaped, making input byte
  length a conservative upper bound on input tokens. Reserve additional provider
  context for instructions, schema and up to 8,000 output tokens. Operators must
  select a model whose context supports this configured ceiling.

Each batch repeats Glossary, Data Domain ancestry, selected Asset and candidate
parent context. Existing Term–Asset pairs are excluded before batching. Terms
sharing the same existing Asset links are grouped, then both axes split without
truncation; every remaining eligible pair appears in exactly one batch. Terms or
Assets with no remaining pairs are absent from requests, and a fully linked scope
completes without a provider call. Displayed Term and Asset counts still describe
the eligible scope before these pair exclusions. At most 256 batches across all
groups are accepted. Distinct exclusion patterns can increase batch count even
though fewer pairs are compared. An oversized single pair or scope
ends with `context_limit`, rather than claiming complete analysis. Provider
context-limit errors also explicitly fail the affected batch. This bounds each
job's call count; the existing SDK bounds retries/timeouts. Calls are sequential.

Only allowlisted catalogue metadata is transmitted: IDs, names, descriptions,
qualified names, types, source identity, Data Domain ancestry, parent containment,
and the `data_type` column attribute. Arbitrary Asset metadata, column defaults,
values, rows, connection settings and credentials are excluded. There are no
first-class term synonym/alias fields in the current model; none are fabricated.
The model sees data delimited as JSON, with a dedicated versioned prompt that
forbids following instructions embedded in metadata. This reduces injection risk;
server eligibility checks and explicit approval remain the enforcement boundary.

The requester needs current Glossary curation and Asset management rights.
Authenticated human Asset reads are catalogue-wide under existing conventions.
The worker rechecks permissions. Accept rechecks scope, term eligibility and
canonical mapping permissions, using row locks and the existing unique pair
constraint. Canonical relationship insertion and review status commit together.
A repeated acceptance is idempotent; reversing a decision returns 409. Decline
creates no mapping. Reviews wait until generation finishes. Audits roll up to the
Glossary and related Term/Asset without storing raw context or reasons.

## Frontend API examples

All routes use the application's normal authenticated session. IDs below are
illustrative existing integer IDs. All timestamps are UTC (the existing API's
naive ISO timestamp convention). POST returns 202 immediately; poll GET until
`status` is `completed`, `incomplete` or `failed`. Only `completed` means the whole
scope was analyzed. `completed_batches` counts structured responses processed;
`failed_batches` includes provider failures and responses containing invalid IDs,
so an invalid-ID response can contribute to both counts. Incomplete analyses can
contain actionable valid proposals. Failed analyses can have no proposals.

```http
POST /glossaries/12/ai-mapping-analyses
Content-Type: application/json

{"asset_id": 40}
```

```json
{
  "id": 7, "requester_id": 3, "glossary_id": 12, "asset_id": 40,
  "scope_context": {"id": 40, "name": "customers", "qualified_name": "crm.customers", "type": "table", "definition": "Customer records", "source_system": {"id": 2, "name": "CRM", "domains": []}, "data_type": null, "parents": []},
  "status": "queued", "prompt_version": "term-asset-mapping-v1",
  "model_identifier": "gpt-5.4-mini", "provider": "openai",
  "term_count": 0, "asset_count": 0, "total_batches": 0,
  "completed_batches": 0, "failed_batches": 0, "failure_code": null,
  "created_at": "2026-11-05T12:00:00", "updated_at": "2026-11-05T12:00:00",
  "completed_at": null, "suggestions": []
}
```

```http
GET /glossaries/12/ai-mapping-analyses/7
```

```json
{
  "id": 7, "requester_id": 3, "glossary_id": 12, "asset_id": 40,
  "scope_context": {"id": 40, "name": "customers", "qualified_name": "crm.customers", "type": "table", "definition": "Customer records", "source_system": {"id": 2, "name": "CRM", "domains": []}, "data_type": null, "parents": []},
  "status": "completed", "prompt_version": "term-asset-mapping-v1",
  "model_identifier": "gpt-5.4-mini", "provider": "openai",
  "term_count": 1, "asset_count": 2, "total_batches": 1,
  "completed_batches": 1, "failed_batches": 0, "failure_code": null,
  "created_at": "2026-11-05T12:00:00", "updated_at": "2026-11-05T12:00:05",
  "completed_at": "2026-11-05T12:00:05",
  "suggestions": [{
    "id": 9, "business_term_id": 123, "asset_id": 456,
    "reason": "The column description identifies the customer identifier.",
    "term_context": {"id": 123, "name": "Customer identifier", "definition": "Stable identity of a customer", "parent_id": null, "kind": "business_term"},
    "asset_context": {
      "id": 456, "name": "customer_id", "qualified_name": "crm.customers.customer_id",
      "type": "column", "definition": "Stable identity of a customer",
      "source_system": {"id": 2, "name": "CRM", "domains": []}, "data_type": "varchar",
      "parents": [{"id": 40, "name": "customers", "qualified_name": "crm.customers", "type": "table", "definition": "Customer records", "source_system": {"id": 2, "name": "CRM", "domains": []}, "data_type": null}]
    },
    "status": "pending", "reviewer_id": null, "decided_at": null
  }]
}
```

`term_context` and `asset_context` are display snapshots of allowlisted context;
no additional frontend requests are needed to render a proposal.

```http
POST /glossaries/12/ai-mapping-analyses/7/suggestions/9/accept
```

No request body. Returns the same suggestion object shown above with
`"status": "accepted"`, `"reviewer_id": 3` and
`"decided_at": "2026-11-05T12:01:00"`. A decline uses the same response shape:

```http
POST /glossaries/12/ai-mapping-analyses/7/suggestions/9/decline
```

It sets `"status": "declined"` and creates no relationship. These two examples
are alternatives for a pending proposal. GET keeps all decided items. Neither
endpoint accepts replacement Term or Asset IDs.

HTTP errors use the existing `{"detail": "..."}` shape: 403 for lost authority,
404 for missing/inaccessible records, 422 for unsupported selections, 409 for
changed eligibility or conflicting decisions, and 503 when generation is not
configured. Worker failures use sanitized codes: `provider_timeout`,
`provider_rate_limit`, `provider_error`, `invalid_response`,
`invalid_candidate_ids`, `context_limit`, `authorization_changed`,
`provider_unavailable`, `provider_configuration_changed`, `worker_interrupted`,
`worker_lost`.

OpenAPI generated from the FastAPI/Pydantic models remains the API contract.
The existing adapters implement SDK Pydantic parsing for
[Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

## Clear a saved analysis

`DELETE /glossaries/{glossary_id}/ai-mapping-analyses/{analysis_id}` returns 204
and atomically removes an analysis and all its proposals/decisions.
Current Glossary curation and selected Asset source-management rights are
required, including when that Asset is archived. Queued/running analyses can also
be cleared: workers check for deletion before each provider call and lock the
analysis before persisting results. An already in-flight provider call may finish,
but its results are discarded and no subsequent batches are started.
Missing/already-cleared analyses return 404. Accepted canonical Term–Asset
links and append-only audit receipts remain. Other analyses are unaffected.

The AI mapper's confirmed **Clear analysis** action calls this endpoint, then
removes its `analysis` query parameter and returns to setup. Failed deletion
keeps the review list and URL for retry. This is explicit cleanup of the current
run; there is no automatic retention policy or new migration.

## Data Domain boundary

Only Database/Table scopes in the Glossary's exact Data Domain are offered by
`GET /glossaries/{glossary_id}/ai-mapping-analyses/available-assets`. Search and
pagination apply after the Source System Data Domain filter. Unassigned sources
are excluded; a caller cannot select another domain through query parameters.
Enqueue and worker context construction validate every non-archived scope Asset,
including descendants reached through Contains edges. Canonical mapping creation
rechecks the locked Term's Glossary and Asset Source System domains before writing,
including idempotent acceptance retries. Administrators do not bypass this rule.
Existing review cleanup and declining remain available under their existing rights.

From `server/`, audit persisted canonical assertions without changing data:

```bash
uv run python -m scripts.audit_term_asset_domains
```

The 2026-11-05 development audit found zero canonical mappings, zero analyses and
zero suggestions. Existing demo seeds do not create canonical Term–Asset mappings;
logical-model and Product–Term relationships remain separate. No link repair,
new assertions, database reset or reseed was needed for this rule.
