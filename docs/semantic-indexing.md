# Semantic Indexing and Retrieval

[Marketplace guide](README.md) → [Ask the Agent](agentic-chat.md) → Semantic Indexing and Retrieval

Semantic discovery helps people find catalogue content by meaning as well as exact wording. A person may ask about “keeping customers” while a useful record describes “customer retention.” Embeddings provide a way to identify related meaning, and keyword matching keeps names and precise business vocabulary useful.

The marketplace separates **preparing a searchable representation** from **answering a search request**. Semantic indexing prepares derived metadata in the background. Hybrid retrieval uses that preparation, current catalogue records and keywords to find candidates when someone asks a question.

Neither service changes a business definition, certifies a product or approves data use. The authoritative catalogue remains in PostgreSQL.

## The services and their responsibilities

| Component                    | Responsibility                                                                                                                                                   |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **PostgreSQL catalogue**          | Holds the actual products, terms, Use Cases and curated associations, with their current metadata and governance state.                                          |
| **Semantic indexing queue**  | Holds durable requests to refresh or remove derived representations. It tracks work independently of a browser session.                                          |
| **Representation builder**   | Converts eligible metadata into consistent, bounded text for meaning-based discovery.                                                                            |
| **Embedding model manager**  | Validates the pinned local model artifact and controls loading and release of its runtime. A downloaded model and a model loaded in memory are different states. |
| **Embedding service**        | Converts document text or a question into a validated numeric representation, called a vector.                                                                   |
| **Qdrant vector store**      | Stores and searches derived vectors. It does not own catalogue records or determine permissions.                                                                 |
| **Hybrid retrieval service** | Combines candidates from vector and keyword search, optionally follows direct curated associations and returns current authorised records.                       |
| **Marketplace AI**           | Uses retrieval and detail tools to generate a sourced answer. It is a consumer of these services, not the indexing worker.                                       |

The implemented embedding backend uses local `Qwen/Qwen3-Embedding-0.6B` with 1,024-dimensional normalised vectors. The generation model for [chat](agentic-chat.md) is configured separately. Replacing one does not replace the other.

## What is indexed

The semantic representation builder supports three public business entity types and one protected type (Data Issues, described below):

| Entity            | Eligibility for vector indexing                                             | Main meaning included                                                                   |
| ----------------- | --------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| **Data Product**  | Published. Certification is not a separate indexing requirement.            | Name and definition.                                                                    |
| **Business Term** | Belongs to a Public glossary, has a published revision and is not archived. | Published name, definition and explicitly supported synonym or abbreviation properties. |
| **Use Case**      | Active.                                                                     | Name, description, business objective and expected value.                               |

Draft definitions are not substituted for the published term revision. Product lifecycle and term-publication rules therefore affect semantic coverage, even when a record can be found elsewhere in the catalogue.

Private glossary terms are never embedded, either as independent terms or as related context on public products and Use Cases. This exclusion applies even to administrators and glossary owners. Public draft terms remain readable and discoverable through ordinary keyword search and glossary browsing; they are not embedded until published.

After deploying this privacy correction, use the existing explicit reindex workflow for all Business Terms, Data Products and Use Cases. Ineligible private terms must have their old vectors removed, and related context must be rebuilt without private vocabulary. Reconciliation alone does not identify a previously built, otherwise healthy representation as policy-stale. A code deployment does not erase existing vectors. Authoritative retrieval additionally applies the caller's current glossary visibility before returning results. Independent agent requests retain their configured domain and tool grants.

### Data Issues (protected)

Every Data Issue, in any lifecycle stage including Closed, is indexed as a protected `data_issue` entity so the `data_issue_find_similar` MCP tool can find look-alike issues and reusable Resolutions. The core document uses stable headings (title, Problem, Observed outcome, Expected outcome, Issue type, Affected domain, Affected entity, Business impact, Remediation approach, Resolution, Verification notes); the context document is a compact title, type, domain and subject summary. Identifiers, timestamps and audit data are not embedded, and only `domain_id` and `status` are stored beside the vector.

Data Issues never appear in public discovery, `search_marketplace`, the assistant's graph tools or relationship expansion. Participant visibility cannot be pre-filtered per person in the vector store, so the tool over-fetches a bounded pool of candidates and authorizes and hydrates every result from PostgreSQL; hidden issues and their text are never returned. Issue creation, edits, subject changes, closure and deletion queue indexing jobs in the same transaction. Renamed Domains or subject entities are picked up on the next issue rebuild or reindex.

The search considers at most 100 semantic candidates before current visibility and remaining filters. Reaching that limit returns `truncated=true` and a warning, including when no visible matches remain. An empty bounded result does not establish that no similar issue exists. Narrow the Data Domain or lifecycle statuses and retry, or use `data_issue_search` for keyword discovery.

To backfill existing issues after migration `0107`, run `uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100` (add `--dry-run` first). Reindexing is idempotent. Scores are cosine similarities: 0.80 and above is labelled "Very similar", 0.65 and above "Similar", otherwise "Possibly related". A similar issue is a lead for review, never a confirmed duplicate.

Data Domains and glossaries can contribute context, but are not independent semantic result types here. Technical assets, source-system connection settings, technical lineage, Data Use Contracts, access requests, owners' profiles and arbitrary term properties are not vector-indexed by this builder. The availability of a record in [universal catalogue browsing](README.md) should not be confused with semantic index eligibility.

## Two representations: core and context

Each eligible entity can have two separate representations:

- **Core** describes the entity's own meaning. For a product, its name and definition provide the basis for semantic matching.
- **Context** describes its business surroundings: its name, domain, glossary where applicable and a bounded selection of direct, eligible curated links to products, terms and Use Cases.

For example, a product's own description might concern customer interaction records. Its context may connect it to the Customer domain and published business concepts. A question can match either the description itself or the surrounding business context.

Context follows stored relationships. It does not infer that two entities are related merely because their descriptions are similar, and it does not follow an unlimited chain through the catalogue. A Business Term's draft product-link proposal does not become published evidence simply by being present in a working revision.

Text is normalised to plain text, ordered deterministically and limited in length. The `marketplace-representation-v2` recipe applies both the configured character maximum and a 65,535-byte UTF-8 ceiling, omitting an incomplete trailing code point. The byte ceiling is retained for representation/hash and model-input compatibility, not PostgreSQL TEXT capacity. Changing it requires a new representation version and an explicit reindex; increasing a character setting alone does not remove it. The builder removes script/style content and normalises whitespace while retaining meaningful text. Its content hash incorporates the representation recipe and relevant filter metadata. This lets the worker recognise unchanged content and detect when a different preparation recipe requires rebuilding.

## How indexing works

```mermaid
flowchart LR
    A[Catalogue metadata] --> B[Durable indexing request]
    B --> C[Worker claims work]
    C --> D[Build eligible core and context text]
    D --> E[Local embedding service]
    E --> F[Write vectors to Qdrant]
    F --> G[Verify freshness and record completion in PostgreSQL]
    D --> H[Remove obsolete vectors when no longer eligible]
```

An indexing request is processed in these stages:

1. **Queue work.** A caller or administration command records a durable job for an entity and the requested representation kinds. Enqueueing does not itself perform inference.
2. **Claim the job.** The API-hosted background worker (or an explicitly managed standalone worker) claims eligible work and coordinates ownership so competing workers do not independently finalise the same entity.
3. **Read a source snapshot.** The worker builds the eligible text and a fingerprint of the metadata used to build it. If the entity is absent or no longer eligible, it prepares removal of obsolete vectors instead.
4. **Check what changed.** Existing representation hashes and model identity identify work that can be reused and work that needs a new embedding.
5. **Generate vectors.** The local embedding service loads the validated runtime when needed, processes bounded batches and validates dimensions, numeric values and normalisation.
6. **Persist derived data.** The worker records write intent, writes deterministic vector points to Qdrant and waits for acknowledged persistence. A repeated refresh replaces the same representation instead of adding a duplicate point.
7. **Recheck freshness.** Before finalising, it checks that source metadata and the intended model configuration still match. Concurrent changes cause retry rather than successful completion of stale work.
8. **Complete or retry.** Only after the required persistence and freshness checks does it mark the work complete. Retryable failures use bounded backoff; invalid data or exhausted attempts require investigation.

A semantic index record holds tracking information, including representation kind, text/hash, model revision, status and an external vector reference. The vector itself is stored in Qdrant. An indexing job records work state; it is not a second copy of the business entity.

### Freshness is asynchronous

A saved business record and its searchable vectors need not change at the same instant. The worker must be enabled, available and given the appropriate work.

When `SEMANTIC_INDEXING_ENABLED=true`, catalogue write services enqueue durable refresh jobs in the **same PostgreSQL transaction** as the metadata change. A rollback also removes its jobs. Coverage includes immediate Business Term publication, subsequent revision publication, archive/restore, Data Product and Use Case creation and updates, product–use-case and use-case–term association changes, glossary changes (including privacy and domain moves), domain changes/deletion, product deletion, and relationship-type updates/retirement. Product–term and term–term draft edits take effect in the index when the owning Business Term revision is published.

Each change refreshes the entity and its directly associated context. Glossary and domain changes enumerate affected identities in bounded database pages, including neighbours outside the changed glossary/domain. The worker compares current representation hashes to avoid unnecessary embedding calls. Jobs from separate committed transactions may coexist; worker fencing and retries preserve idempotent processing.

Making a glossary Private queues refreshes that remove its terms' vectors and remove those terms from related public context. Privacy changes rebuild **current** metadata rather than unconditionally deleting vectors: an older job processed after a subsequent Public change must preserve the now-public representation. Actual entity deletions queue explicit cleanup before associations disappear. Visibility checks still apply immediately while asynchronous cleanup is pending.

This coverage uses explicit application write services, not blanket ORM hooks. Indexing disabled during a change, historical records, direct SQL/seed writes and imports outside those services require an explicit initial or recovery reindex. The background worker and vector provider must be available; committing metadata does not synchronously perform embedding inference.

Indexing is off by default. Configure Qdrant and a pinned local model or hosted
embedding provider, set `SEMANTIC_INDEXING_ENABLED=true` in the server
environment and restart the API. Startup then prepares the configured model and
starts indexing in the API process. It reuses the API's embedding service and model manager;
blocking database and inference work uses the existing thread offloading. No
separate indexing command or Python process is required. The worker drains due
queued batches on startup, then checks again after an idle hour
(`SEMANTIC_BACKGROUND_INTERVAL_SECONDS=3600`, configurable from 1 to 86,400
seconds). This is incremental queue processing, not an hourly full-catalogue
rebuild. Changes or retries becoming due while idle can wait until the next check.

Startup creates or validates the configured Qdrant collection, fills missing payload
indexes and registers the model if no model is active. Preparation shares the
administrator setup lease across API instances. An existing active model must match;
startup never switches it, deletes vectors or downloads local weights. Supply the
embedding provider configuration and a reachable `QDRANT_URL` (and matching local
files for Qwen). Collection preparation has a separate bounded 180-second budget
(`QDRANT_COLLECTION_TIMEOUT_SECONDS`), rather than sharing the 30-second search/write
budget. Individual requests and transport retries remain bounded.
If the server lacks a model revision or Qdrant endpoint, Settings reports that
indexing is not configured. Startup waits without periodic retries. If a
configured dependency fails, Settings and server logs report the failure, and
startup retries after at most 30 seconds. HTTP remains available.
The Azure deployment launcher defaults to its bundled Qdrant at
`http://127.0.0.1:6333`; an explicit endpoint or indexing opt-out is preserved.
Fresh worker heartbeats continue during the idle hour.
Shutdown wakes the worker and stops it before shared model resources are released.
API indexing and retrieval share embedding capacity, so large backlogs can contend
with interactive searches. For independent scaling or failure/memory isolation,
set `SEMANTIC_BACKGROUND_ENABLED=false` and retain external worker supervision.
An existing fresh worker heartbeat/start reservation suppresses duplicate
automatic starts across API instances.

Current record loading during retrieval protects what metadata is returned, but cannot make an unindexed record appear in vector search. Keyword retrieval can provide another route to current eligible records while vector coverage catches up.

## Configure a local vector store

For an optional local semantic search setup, install a Qdrant release for your
operating system and architecture. Verify the download against its release
checksum. Bind the service to loopback, then confirm the collections endpoint
responds before configuring `QDRANT_URL=http://127.0.0.1:6333`.
[Qdrant releases](https://github.com/qdrant/qdrant/releases)

```bash
curl --fail http://127.0.0.1:6333/collections
```

Also configure the [embedding runtime](#model-and-vector-compatibility).
PostgreSQL remains the source of catalogue data. Plan for derived indexes to
be rebuilt when changing the model or restoring the catalogue.

## Model and vector compatibility

The model registry records one active configuration for new indexing work, using an exact model revision and approved local artifact path. Activating a registry row does not download a model or enqueue a reindex.

A vector collection belongs to a compatible model revision, dimension, distance metric, normalisation and preprocessing recipe. Vectors from incompatible spaces must not be compared. The implementation uses cosine distance with normalised vectors, and deterministic point identities distinguish entity, representation kind and model space.

A model change therefore requires a deliberate migration of derived search data: provision the artifact and compatible collection, select the configuration, enqueue rebuilding and verify results. Existing authoritative business metadata remains in the catalogue throughout. Follow the [backend operational guide](../server/README.md#developer-startup-and-operational-quick-reference) for the implementation's provisioning workflow.

## How a question becomes ranked results

Hybrid retrieval runs when a chat tool searches or an authenticated client calls the semantic search API.

1. **Normalise the question and derive permitted filters.** Entity types, lifecycle filters and any requested domains are constrained by server-owned context. Default discovery covers Published products, published terms and Active Use Cases, excluding drafts and archived content.
2. **Embed the question once.** The embedding service produces the query vector for the configured model space.
3. **Run independent candidate searches.** Qdrant searches core and context representations separately. PostgreSQL supplies keyword candidates from current catalogue metadata. Hybrid mode combines those sources; explicit Keyword and Vector modes use their selected source families.
4. **Load candidate records from PostgreSQL.** A vector hit supplies an identity and evidence, not proof of existence, current status or access. Candidates that cannot be loaded under current rules are removed.
5. **Combine ranking evidence.** Weighted reciprocal rank fusion combines positions from the core, context and keyword lists. Controlled boosts account for exact names, supported synonyms and requested domains. Raw vector similarities from different representations are not simply added together.
6. **Optionally follow curated links.** A bounded set of promising seeds can contribute direct relationship candidates. This expansion is one hop, using eligible stored relationships rather than inferred semantic links.
7. **Reload and finalise.** The service rechecks all surviving entities and relationship evidence after expansion, applies the final ranking and returns a bounded page with concise reasons.

The resulting score orders candidates. It is not a probability, a percentage confidence, a quality score or approval for a Use Case. Reasons such as a description match, business-context match or curated relationship explain the evidence behind discovery.

Domain responsibilities grant management authority; they are not automatically treated as a read restriction limiting a person to their own domains. Actual read rules and server-authorised filters remain decisive.

Keyword matching runs against the full currently eligible, authorised PostgreSQL
population before ranked candidate limits are applied. Exact names, supported
exact synonyms, name prefixes, approved-text phrases and token overlap retain
their existing priority and deterministic ties. Only bounded identity/name/score
rows leave SQL for candidate fusion; the catalogue is not loaded into Python.
`RETRIEVAL_KEYWORD_SCAN_LIMIT` remains accepted as a legacy per-entity-type cap on
**ranked matches**, intersected with the requested keyword candidate bound. It no
longer excludes later identities before matching. Final page limits, current
visibility checks, and SQL/stage/request deadlines are unchanged. Very broad
matches may still reach a deadline; a timeout is not an empty successful search.

The five-revision fresh-install baseline includes these retrieval objects through
the explicit [deployment migration process](deployment.md). Its relationship/index
phase creates a normalized-text trigram
GIN index and an exact lower-name B-tree index for Use Cases. The prefilter is
only a lexical superset; existing per-field scores and authorization still decide
the results. It neither requires vectors nor changes business records.

The migration reuses or creates the trusted `pg_trgm` extension in `public`.
An existing installation elsewhere fails with an operator message rather than
relocating shared objects; the operator must review that placement before retrying.
The migration role needs the appropriate extension/index privileges.
These ordinary transactional index builds block writes to `use_case` while
building; schedule a maintenance window and check storage/headroom for the GIN,
B-tree and temporary build work on large inventories. They add write-maintenance
costs. A failed upgrade must not activate the release. Downgrade removes only the
two indexes, preserving all records and the shared extension; roll back the
application release with it. No automatic startup migration or catalogue reset
is needed.

### Partial dependency failures

Semantic search, related-entity discovery and non-streaming Agent conversation
restoration authenticate in a short synchronous session before independent
repository/provider work. Only a plain authenticated context crosses into that
work; current repository authorization remains authoritative. These reads retain
the browser-cookie policy, reject an Authorization header, and deny disabled
accounts and revoked cookies. They do not reserve a request-long authentication
connection while waiting on providers or another SQL checkout. Cancellation
drains in-flight synchronous transactions before their resources are released.

In Hybrid mode, a transient failure of one primary retrieval family can fall back to the other, with a degraded-result warning. For example, temporarily unavailable vectors may leave keyword discovery available.

Fallback is not unconditional. If all primary sources fail, a non-transient failure occurs, or authoritative loading/authorisation fails, the request fails rather than pretending to produce complete results. An empty search, an incomplete search and an unavailable service are different outcomes.

The built-in agent receives degraded evidence and is instructed to disclose the limitation. Its final answer can still be useful, but should be read in that context.

For service startup, worker supervision and incident investigation, follow the [Operations Runbook](operations-runbook.md).

## Operational checks

The following commands run from `server/` in the configured environment. These examples separate inspection from operations that change derived search state.

| Purpose                                                    | Command                                                                                            |
| ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Inspect aggregate jobs and index records                   | `uv run --no-sync python -m app.semantic_index.indexing.cli status`                                |
| Inspect indexing prerequisites without embedding inference | `SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.cli health` |
| Inspect retrieval readiness                                | `uv run --no-sync python -m app.semantic_index.retrieval.cli status`                               |
| Preview a bounded full reindex                             | `uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100 --dry-run` |
| Inspect available queue operations                         | `uv run --no-sync python -m app.semantic_index.indexing.cli --help`                                |

After approved provisioning, operators can run the continuous worker with:

```bash
SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.worker
```

Removing `--dry-run` from a reindex command enqueues work. `reindex-entity`, `reindex-stale`, `retry-failed` and `recover-abandoned` also change queue or tracking state; choose them after diagnosing the condition. Normal API startup includes hourly background indexing when enabled. Use `SEMANTIC_BACKGROUND_ENABLED=false` when running the standalone continuous worker instead.

Record states include Pending, Indexed, Failed, Stale and Deleted. Job states include Pending, Processing, Completed, Failed, Superseded and Cancelled. A job is not a vector, and a completed job is not a guarantee of retrieval relevance.

For the demonstration environment used while writing this guide, the status command returned 255 completed jobs, 372 Indexed records and no pending jobs. This is an observed snapshot, not a required deployment total, a freshness guarantee or a semantic-quality benchmark.

| Symptom                                               | What to check                                                                                                                 |
| ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| A catalogue record is absent from semantic results    | Eligibility, whether it was enqueued, representation state, active model space and whether the question matches its metadata. |
| Updated wording does not affect meaning-based matches | Invalidation coverage and whether the appropriate core or context reindex completed.                                          |
| Many Pending jobs remain                              | Whether the worker is enabled and running, its dependencies and claim/retry state.                                            |
| Failed or repeatedly retried jobs                     | Sanitised error category, provider readiness, source changes and model/vector compatibility.                                  |
| Keyword results work but vectors do not               | Local model artifact/runtime readiness, embedding service and Qdrant availability.                                            |
| Agent generation fails but retrieval works            | The separate OpenAI provider configuration and [chat readiness](agentic-chat.md#when-discovery-cannot-complete).              |

Reference implementations: [representation builder](../server/app/semantic_index/representations/builder.py), [indexing processor](../server/app/semantic_index/indexing/processor.py), [hybrid retrieval](../server/app/semantic_index/retrieval/service.py), [ranking](../server/app/semantic_index/retrieval/fusion.py) and [operational commands](../server/app/semantic_index/indexing/cli.py).

Return to [Ask the Agent](agentic-chat.md), or compare the separate [MCP discovery interface](mcp.md).

## Administrator settings

Open the profile menu → **Settings → Semantic services**. The existing settings
shell now has a separate section for semantic indexing and the embedding service.
The **Semantic indexing** card is green when a standalone worker publishes a fresh
heartbeat and red when no worker is live. Qdrant readiness and configuration
problems are shown separately; a dependency warning does not mean a live worker
process has stopped. Status refreshes every five seconds while the section is
open, with manual refresh and retry actions.

The **Qwen embedding model** card is green (**Configured**) when a pinned Qwen
revision is configured and matching model files are available in the local model
folder. It is red when configuration or files are missing or invalid. This offline
availability check does not download anything, import inference dependencies or
load weights into memory. A separate informational label shows whether the model
is loaded in the API process serving this request.

Qwen runs inside the Python process using it, rather than a standalone embedding
server. API-hosted indexing shares the API model manager; an externally running
indexing worker owns its own manager and model instance. Consequently an unloaded API model does not turn an available Qwen
configuration red, and loading it in one process does not imply another process
has loaded it. The UI offers **Start indexing** to retry automatic startup, or to
launch the standalone worker when background mode is disabled; it has
no embedding-server start control. The existing admin embedding-start endpoint
remains available for explicitly loading the configured model in the API process,
subject to its existing artifact and deployment policy.

Indexing liveness comes from persisted worker heartbeats, including when the queue
is empty. Heartbeats are sent every ten seconds and expire after 45 seconds.
**Start indexing** wakes the API's existing background service when enabled. With
`SEMANTIC_BACKGROUND_ENABLED=false`, it starts the existing worker command as a
separately running local process, supervised by the API instance that accepted the request. A durable startup
reservation prevents concurrent admin requests from launching duplicates. Workers
started outside Settings also publish heartbeats, so the panel recognizes them.
For external workers, enable indexing in both the API and worker environments so
catalogue changes continue to enqueue jobs.
API shutdown stops its own background task and child workers and leaves externally supervised
workers alone. A crashed worker becomes unavailable when its heartbeat expires;
API-owned startup failures are also reported by the local supervisor.

Opted-in deployments with the required configuration prepare and start at
server startup. Starting requires
`SEMANTIC_INDEXING_ENABLED=true`, a provisioned active model and
a compatible, ready vector collection. For recovery or an approved model switch,
use **Enable semantic indexing**, immediately
beside **Refresh status**, to open the compact setup dialog. It preselects the
environment-configured Azure OpenAI deployment or available pinned local Qwen model
and displays only its provider, deployment and dimensions. Credentials stay in the
environment. Missing local model files must still be provisioned by an operator;
Settings never installs dependencies, downloads weights or overrides deployment policy.

**Prepare** validates or creates the configured Qdrant collection, then registers
and activates the matching model transactionally using the existing registry.
Repeated preparation reuses the same row. PostgreSQL fencing prevents simultaneous
preparations across API instances. An incompatible collection produces a conflict;
no collection or former model is deleted. Changing an active model requires explicit
confirmation and stopped workers. Registration changes use existing administrative
audit receipts. No new database migration is required.

After **Model prepared**, **Start indexing** uses the existing API-owned supervisor
or background service and durable startup reservation described above. Success appears only after a fresh
worker heartbeat and compatible vector-store health have been observed. The request
waits up to 15 seconds; if startup remains pending, it returns an actionable `503`,
not a ready result. The open dialog continues checking status, so a delayed heartbeat
can still produce **Indexing service ready** without another launch. Reopening the
dialog reconstructs preparation and readiness from the registry and live health.
The deployment can use the default API-hosted service, allow the existing local
worker launcher, or run an externally supervised worker; Settings does not manage
systemd or create a second worker implementation.

Starting a worker processes existing queued jobs; it does not automatically enqueue
a full catalogue rebuild. Existing reindex commands remain explicit operations.

Statistics split indexed items into **Data Products**, **Use Cases** and **Business
Terms**. Each entity counts once if it has at least one indexed core/context record
for the active model ID, revision and dimensions. Old revisions, failed, stale and
deleted representations do not count. The figures come from SQL tracking metadata;
they do not perform a live Qdrant reconciliation. Pending, processing and failed
queue totals describe model-independent jobs across the catalogue.

Apply migration `0050_semantic_worker_heartbeat` before using the section or starting
workers with this release. Restart previously running workers after the upgrade so
they publish heartbeats. It adds only liveness metadata, with the standard creation
and update timestamps; downgrade removes only that metadata. Existing vectors,
semantic index records, catalogue entities and queued jobs are preserved.

The browser-session admin API exposes `GET /admin/semantic-services`,
`POST /admin/semantic-services/embedding/start` and
`POST /admin/semantic-services/indexing/start`. Starts return HTTP 202 with a fresh
status snapshot. Repeated starts are safe; status and start access are admin-only.
The compact workflow adds admin-only `GET /admin/semantic-services/setup`,
`POST /admin/semantic-services/prepare` (with `configuration_id` and optional
`confirm_model_switch`) and `POST /admin/semantic-services/start`. The prepare
identifier is a fingerprint of safe server-owned vector identity; client-supplied
provider or dimension overrides are rejected. The last endpoint returns `200` only
with observed readiness. All setup responses are non-cacheable. Existing `/api`
aliases and the legacy `202` start endpoints remain supported.
Operational responses exclude local filesystem paths, connection URLs, credentials
and raw provider exceptions.
