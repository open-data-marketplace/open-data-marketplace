# Open Data Marketplace API

> Screenshot refresh, 2026-10-27: application images show the current redesigned UI and local demo records. Subjects, roles, sample counts and states may differ from earlier examples; see the capture manifest and historical limitations.

## Business Glossary Excel editing

See the [Excel workbook contract and API workflow](../docs/glossary-excel-import.md)
for glossary export, staged validation/remediation, transactional commit, deployment
limits and temporary-session retention. Apply the shipped migration head before
using these endpoints and schedule the documented expiry cleanup command.

## Run locally

Follow the [installation guide](../docs/installation.md#prerequisites) first. Install dependencies with `uv sync --locked` or reuse an approved, pre-provisioned Python environment. Apply migrations with `uv run --no-sync alembic upgrade head`, then start the API:

```bash
uv run --no-sync uvicorn app.main:app --reload --no-access-log --host 127.0.0.1 --port 8000
```

### Authentication and MCP dependency compatibility

FastMCP is bounded to the maintained 3.x contract, with Authlib 1.9.1 or newer
within 1.x. This retains current authentication hardening without the deprecated
JOSE import used by FastMCP 2.x. OIDC continues using Authlib's HTTPX2 transport
and Joserfc verification; signed local-provider tests cover its claim checks.

Marketplace preserves canonical name-keyed tool lookup and existing discovery
schemas through its small registration adapter. Transport middleware validates
the advertised arguments against their original Python types before SDK execution,
so rejected identifiers cannot enter SDK validation logs. REST/MCP permissions
and publication behavior remain enforced by the shared application services.

### Environment and callback logging

`ENV` defaults to `DEVELOPMENT` when omitted, as shown in `.env.example`.
Set `ENV=PRODUCTION` in production deployments. Values are case-insensitive;
unknown values abort startup. The existing CI value `ENV=test` is accepted as a
development-mode alias.

In production, the application automatically suppresses Uvicorn access-log
entries for OIDC callbacks, including `/api/auth/oidc/callback`, redirects and
failures, so authorization codes and state never enter those access records.
The policy is installed on application import and reasserted during startup;
it also covers supervisors that disable ASGI lifespan handling. Ordinary access
logs and sanitized application failure categories remain available. The filter
does not change the callback request or interfere with token exchange.

Configure reverse proxies and external request collectors separately to omit
callback query strings; the application cannot control logging upstream of it.

### Outbound API TLS verification

```dotenv
VERIFY_TLS=true
# Optional: EXTRA_CA_CERTS=/path/to/operator-managed/root-ca.pem
```

- `true`: validate server TLS certificates. Default and required for production.
- `false`: skip server TLS certificate validation. **DEVELOPMENT ONLY.**

Values are case-insensitive: `true` or `1` enables verification; `false` or `0`
disables it. Surrounding whitespace and one matching pair of single or double
quotes are accepted, including literal `"true"` values from deployment portals.
Blank, malformed and unknown values emit a WARNING and fall back to `true`,
keeping certificate verification enabled without blocking startup.
`ENV=PRODUCTION` rejects every disabled form and aborts startup with
`VERIFY_TLS=false is not permitted in PRODUCTION`; it is never silently overridden.
Startup logs an explicit WARNING whenever verification is disabled.

`EXTRA_CA_CERTS` is an optional comma-separated list of PEM certificate paths.
Unset or blank retains normal default verification. Relative paths resolve from
the server directory, regardless of the launch working directory. For example,
local development can point to an approved PEM file outside the checkout;
multiple files use `EXTRA_CA_CERTS=/path/first.pem,/path/second.pem`.
Each file may contain multiple PEM certificates. Missing, unreadable, empty,
malformed files and empty list entries fail startup, even with the development
debugging escape hatch enabled.

At startup the application regenerates `.certificates/ca-bundle.pem` under the
server directory, combining normal system roots, certifi's public CA certificates
and every configured additional certificate. Clients retain system trust and use
this combined bundle through an SSL context; neither certifi nor global Python
SSL settings are modified. The directory must be writable by the application.
Startup logs only the number of additional certificates, never their contents.
Existing clients cache the trust context until restart.

Operators who need additional trust must provision their approved PEM files outside the repository and deployment artifact. Configure their absolute paths through `EXTRA_CA_CERTS`. See the [deployment trust configuration](../docs/deployment.md#outbound-api-ca-certificates).

The shared setting applies to synchronous and asynchronous generation clients,
hosted embedding API clients, and Unity Catalog REST clients. It applies equally
to every configured endpoint, without hostname or provider-specific exceptions.
Existing endpoint environment variables and source connection host/port settings
still determine which services are called; restart processes after changes.
Credentials, authentication headers, retries and timeouts are unchanged.

Database/PostgreSQL, OIDC/Entra authentication, model downloads, Azure/storage SDKs
and unrelated third-party transports are unaffected. Qdrant retains its separate
`QDRANT_VERIFY_TLS` policy, which requires verification.

**Security warning:** disabling verification exposes outbound connections and
credentials to TLS interception / man-in-the-middle attacks. Do not use this as
a production workaround or globally disable Python TLS verification or warnings.
The proper long-term approach is for development and production environments to
trust the required organization's CA certificates through an approved CA bundle
rather than disabling verification.

### Text budgets after the PostgreSQL migration

PostgreSQL TEXT does not impose the former MySQL TEXT ceiling. The following
existing limits remain explicit application compatibility contracts; this
migration does not silently increase accepted payloads or model input sizes.

| Content | Retained limit | Purpose |
| --- | --- | --- |
| Business Term definition | 65,535 UTF-8 bytes | Existing definition API payload contract. |
| Publishing-v1 output Asset description | 65,535 UTF-8 bytes for nonblank text | Existing publication profile; omission and null/blank clearing keep their current meaning. |
| DBML Entity/Attribute definition | 60,000 UTF-8 bytes each | Bounded reviewed-import metadata, alongside the file/entity limits. |
| Logical Model import description | 20,000 characters and 60,000 UTF-8 bytes | Bounded review request; neither limit replaces the other. |
| Semantic representation v2 | Configured character maximum and 65,535 UTF-8 bytes | Stable normalized text, hashes and embedding input; incomplete trailing code points are omitted. |

Revising API/import budgets requires an explicit contract decision and Unicode
boundary validation. Revising semantic text budgets also requires a new
representation recipe version and an explicit reindex. The byte ceilings are
not token limits; the embedding backend applies its own model tokenization.
See [semantic indexing](../docs/semantic-indexing.md) and
[Logical Data Model import](../docs/logical-data-model-import.md).

### Database revision required at startup

The pre-production history is consolidated into five ordered
[baseline revisions](migrations/README.md), ending at `pg_0005_reference_data`.
The current head, `pg_0006_product_data_format`, adds the format discriminator
and classifies existing products as structured.
The baseline is for empty PostgreSQL databases. It is not a MySQL data-transfer
or revision-adoption procedure: never stamp an existing installation into it.
Existing data requires a separately reviewed transfer, schema comparison and
reconciliation plan. Removed feature-era revisions are not runnable commands.
This includes the former PostgreSQL feature branches: these baseline files now
contain their final schema. An older installation already recorded at the fifth
revision is not automatically equivalent to the rewritten baseline.
Feature tables described below are included in the current baseline; deploy
with `uv run alembic upgrade head`, not an individual historical revision.

Before starting any API process, apply the shipped migrations to its configured
database from `server/`:

```bash
uv run alembic upgrade head
```

Startup compares the database's Alembic revision with the head revision(s) in
the deployed application's migrations. An unversioned, older, newer or otherwise
mismatched database aborts startup with both revisions and the migration command.
An unavailable database also aborts startup with sanitized connectivity guidance.
The check runs before provider and background-service initialization and never
creates tables or applies migrations. Ship `alembic.ini` and `migrations/` with
the server. If the database belongs to a newer release, deploy the matching
application instead of downgrading it to make startup pass.

### API throttling

Sensitive APIs return HTTP `429` with `Retry-After` seconds and `Cache-Control:
no-store` before body parsing or business work. Direct URLs and `/api` aliases
share their allowance even behind a configured ASGI path prefix. Failed requests also
count in the rolling 60-second window.
Request bodies are limited before parsing: JSON input is bounded to 8 MiB,
other writes to 32 MiB, with an aggregate per-process memory budget equivalent
to four maximum-size bodies. Received bytes consume that budget until the
request finishes; small bodies share capacity and slow clients cannot reserve
unused memory through advertised lengths. Declared and streamed lengths share the limit.
Oversized input receives `413`; exhausted body capacity receives `429`.
Individual upload routes retain their own authentication and smaller limits.

Glossary workbook staging additionally limits resolved cell text, independently
of XLSX ZIP expansion: `GLOSSARY_EXCEL_MAX_RESOLVED_BYTES` defaults to 8 MiB
(range 1 KiB–32 MiB). Remediation shares that limit. Unexpired import sessions
are bounded by `GLOSSARY_EXCEL_MAX_SESSIONS_PER_USER` (default 4, range 1–10)
and `GLOSSARY_EXCEL_MAX_SESSIONS_GLOBAL` (default 16, range 1–64). Admissions
are serialized in PostgreSQL and saturation returns `429`.

Configured MCP mounts use the same path normalization, including `MCP_PATH=/api/partner-mcp`;
trailing slashes, child routes and `/api` aliases share the MCP budget.

| Environment variable | Default | Scope |
| --- | --- | --- |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | 60 | MCP HTTP POST requests, including a configured `MCP_PATH` |
| `AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE` | 10 | Combined password login, registration and OIDC initiation per address |
| `EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE` | 20 | Combined generation, semantic search, catalogue search and suggestions, Markdown documents, source connection tests and scan enqueueing |
| `GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE` | 600 | All HTTP requests across clients |

Use positive integers, at most 60,000 for the first three settings and 600,000
for the global setting. Without category overrides, reducing the base setting
also caps the category defaults. Restart processes after configuration changes.
An address limit always applies. Cookie-authenticated APIs share a signed user
budget across conversations and addresses, even when an ignored `Authorization`
header is supplied. MCP uses the explicit credential's digest when that header is
present, otherwise the signed user ID; bearer scheme casing shares the same budget.
Tokens are never retained in counters. Logout, OIDC callbacks and
ordinary browsing remain available when a sensitive budget is exhausted.

Counters use monotonic time, atomic reservations and bounded memory. A full
active counter registry throttles new callers instead of evicting live counters.
This shared ASGI middleware protects both FastAPI and mounted FastMCP, preserving
streaming bodies. FastMCP's built-in limiter covers its protocol rather than the
entire API. See [FastAPI middleware](https://fastapi.tiangolo.com/advanced/middleware/)
and [HTTP 429](https://www.rfc-editor.org/rfc/rfc6585.html#section-4).

Limits are **per process**, reset on restart, and are not distributed quotas or
daily spending/concurrency limits. The Docker proxy adds a shared ceiling for
all proxied HTTP traffic on that proxy instance. For multiple workers or replicas,
enforce any required deployment-wide sensitive-route or identity quota at a shared
gateway. The limiter
uses the ASGI peer address; configure the server to trust forwarded addresses
only from known proxies. The limiter does not parse raw `X-Forwarded-For`
headers itself. For the documented local Nginx deployment, replace that header
with `$remote_addr` and start Uvicorn with
`--proxy-headers --forwarded-allow-ips=127.0.0.1`, so the limiter receives the
resolved client address without trusting caller-supplied addresses. See the
[deployment configuration and verification steps](../docs/deployment.md).

## Serve the built client

Run `npm run build` from `client/` before starting FastAPI. The server automatically
serves the repository's `client/dist/` at `/`, with built JavaScript and CSS under
`/static/`. The built client can call `/api/*` on the same origin without Vite or
a separate static-file server. Existing unprefixed API routes, OpenAPI, and MCP
remain available; `/api/*` uses the same routes and authorization.

For separately packaged deployments, set `CLIENT_DIST_DIR` to an absolute build
directory containing `index.html`. A missing explicit build or incomplete existing
build prevents startup. Without this setting or a default build, the server runs
as API-only for development. Build before startup or restart after adding it.

The client uses hash navigation, so deep links such as `/#domains` load the entry
page on refresh. Missing files and API routes return 404; no HTML fallback masks
errors. Static files support GET, HEAD, conditional requests, and revalidation
through `Cache-Control: no-cache`. Only files within the build directory are served.
See the [deployment guide](../docs/deployment.md) for HTTPS, environment settings,
migrations, and production process startup.

## Public Markdown publishing

`MARKETPLACE_ACCESS_MODE` is optional: missing, empty or `public` enables Public
Discovery; `private` retains login-first entry. Other non-empty values fail startup.
`GET /config/public` (also `/api/config/public`) returns the effective mode and
existing registration availability without secrets, with `Cache-Control: no-store`.
`GET /auth/session` returns null for absent credentials and rejects invalid or
revoked credentials. Existing authenticated JSON and mutation endpoints retain
their permissions; explicit `/public/...` projections serve the same Vue pages
with approved metadata only. See the [disclosure policy and verification](../docs/deployment.md#public-discovery-and-private-entry).
This setting controls application access, not network exposure, and does not
change local registration, OIDC provisioning or MCP token policy.

In public mode, the API publishes approved, read-only catalogue metadata at `/llms.txt`,
`/markdown/index.md`, and paginated subject indexes and details. Business Rules,
Data Issues and Data Use Contracts retain their signed-in read permissions.
Set `MARKETPLACE_BASE_URL` to the public application URL for canonical entity
URLs. Existing JSON detail APIs retain their default authentication and support
an explicit preferred `Accept: text/markdown` on supported detail routes.

See [Markdown publishing for AI agents](../docs/markdown-publishing.md) for the
complete endpoint list, publication rules, classification inheritance, module
architecture, extension checklist, troubleshooting and crawler commands.

## Server structure

Run server commands from this directory. `app/main.py` assembles the feature
routers; the Uvicorn entry point is `app.main:app`.

```text
app/
  main.py
  core/
    config.py
    dependencies.py
    security.py
    database/
      base.py
      session.py
      model_registry.py
      row_version.py
      transactions.py
  connectors/
    base.py
    errors.py
    models.py
    registry.py
  domains/
  glossaries/
  business_terms/
    models/
  data_products/
  data_use_contracts/
    models/
  use_cases/
  relationships/
    models/
    graph/
  taxonomy/
  semantic_index/
  users/
  activity/
migrations/
tests/
scripts/
  dev_fixtures.py
  seed_default_metamodel.py
  seed_unity_catalog_demo.py
  seed_reference_data.py
  reference_catalog.py
  reference_use_cases.py
  international_domain_fixtures.py
```

Each feature owns its router, API schemas, models and application services.
Existing repositories remain within their features. Relationship types are owned
by the relationships feature even though each type is scoped to one glossary.
The graph subpackage owns graph queries and schemas; term revisions remain with
business terms. The model registry imports all ORM models onto one
declarative base and is loaded by both application startup and Alembic.
There are no legacy root-module compatibility shims. The consolidated baseline
freezes schema and required reference values independently of application imports.

`app/connectors/` defines the connector-neutral technical-metadata discovery
contract. Frozen Pydantic DTOs normalize assets, relationships, scopes, batches,
capabilities and scan summaries without persisting them. `MetadataConnector`
exposes a synchronous `Iterator[DiscoveryBatch]`, so implementations can yield
bounded work instead of retaining all discovered columns. `ConnectorRegistry`
maps stable connector codes to factories. `create_default_registry()` registers
the MySQL implementation in `app/connectors/mysql/` and the Databricks Unity
Catalog implementation in `app/unity_catalog/connector/`; constructing an
empty `ConnectorRegistry` still provides an isolated custom registry.
`app/source_systems/sync_service.py` orchestrates discovery-to-Asset reconciliation.
Unity-specific staging, completion and view deployment live in
[`app/unity_catalog/`](app/unity_catalog/README.md); shared Source scheduling,
queues, policies and identity stay in `app/source_systems/`.

## Databricks Unity Catalog connector (V1)

Set a Source System's `source_type` to `databricks_unity_catalog` and configure
its connection with `connector_type: "unity_catalog"`. Set `host` to the
Databricks workspace hostname without a scheme or path, `port` to `443`,
`username` to `token` (the shared connection contract requires a username), and
`password` to a Databricks personal access token. The password is encrypted by
the existing source-connection service and sent only as an HTTPS bearer token.
Use a workspace-scoped token with the `unity-catalog` API scope and the
necessary metadata-read privileges; the connector rejects disabled TLS settings
and does not store credentials in discovered metadata. Databricks recommends
[OAuth where possible](https://docs.databricks.com/aws/en/dev-tools/auth/pat);
V1 uses the existing encrypted password field for a personal access token.

Connection testing makes one paged catalog-list request with a one-item page
limit to verify endpoint reachability, authentication and metadata-read access;
it does not traverse the catalog hierarchy. Scans use the documented Unity
Catalog REST endpoints for catalogs, schemas and tables, follow `next_page_token`
until absent (including empty pages with a continuation token), and request
columns inline with each table listing. Catalog and schema filters are available
in the generic discovery scope. Set `include_tables` or `include_columns` to
limit lower levels of traversal.

V1 supports only **catalogs, schemas, tables and columns**. It includes ordinary
managed and external tables; views and other Unity Catalog object types are
excluded. It does not discover lineage, permissions, keys, indexes, row counts,
or other broader Unity Catalog metadata.

The API path and pagination contract are documented in the official
[Unity Catalog Catalogs API](https://docs.databricks.com/api/uc-catalogs/v1/catalog)
and [Schemas API](https://docs.databricks.com/api/uc-schemas/v1/schema)
references; table and column discovery uses the
[Unity Catalog Tables API](https://docs.databricks.com/api/workspace/tables/list).

Connector exception classes expose fixed, sanitized user messages and do not
accept raw details. A future connector may chain source exceptions for internal
diagnostics only after ensuring their text and structured fields do not expose
credentials; HTTP-facing code should use the exception's `user_message`.

Configuration still loads `server/.env`, independent of the working directory,
without overriding existing environment variables. `ENCRYPTION_KEY` is validated
when used for signing or credential encryption/decryption; missing or invalid
keys cause an explicit configuration error, never automatic key generation.
Sessions remain synchronous, with `autoflush=False` and
`expire_on_commit=False`.

Services retain explicit transaction boundaries, including activity-recording
commits on entity reads. Business-term queries and insertion live in the feature
repository; services coordinate revision and relationship publication.
Other feature services still perform persistence directly. That is active
implementation, not a compatibility layer; broader transaction/configuration
redesign is separate from removing obsolete API adapters.

## Semantic index persistence

The semantic-index persistence foundation tracks derived search representations
without making them authoritative Marketplace metadata. `semantic_index_record`
stores one representation per entity, embedding type, model ID and pinned
revision; `semantic_index_job` stores repeatable work requests and their retry
lifecycle; and `semantic_model_registry` stores non-secret model configuration.
Vectors stay in a separate vector store, not in PostgreSQL. Existing metadata and
curated relationships remain the source of truth.

Records support `core` and `context` representations. A changed normalized text
or dimension marks its tracking record stale; the uniqueness key allows a new
model revision to coexist with the old one during reindexing. The entity lookup
is already covered by the leftmost columns of that unique index, so it has no
redundant standalone index.

Jobs move from `pending` to `processing`, then to `completed`, back to `pending`
for retry, or to a terminal `failed`, `superseded` or `cancelled` state. Each
claim increments its attempt count; retry scheduling fails the job once its
stored maximum is reached. `SEMANTIC_INDEX_MAX_ATTEMPTS` configures the default
used for new jobs (3 when unset), while each job keeps its chosen limit. Higher
priority numbers (default 0) are claimed first, then older creation times, then
lower IDs.
Claiming requires PostgreSQL row locks and uses `SELECT ... FOR UPDATE SKIP LOCKED`;
the repository leaves commit/rollback to the transaction owner, so the lock
must be held until the claim is committed.

PostgreSQL enforces a single active model configuration through a unique constraint
on a generated slot that is `1` for active rows and `NULL` otherwise. The
activation repository locks registry rows, flushes deactivation before assigning
the unique slot, and activates the chosen pinned revision in the caller's
transaction. Switching back to an older registry row is supported. This
persistence layer delegates representation building, embedding generation,
Qdrant I/O and job orchestration to the components documented below.
The persisted enums use stable lowercase values; adding enum values requires an
explicit PostgreSQL migration.

## Local Qwen3 model lifecycle

`app/semantic_index/model_runtime/` owns artifact validation, acquisition and
process-local runtime lifecycle, not embedding generation. The selected public
[Qwen/Qwen3-Embedding-0.6B artifact](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3)
is a native Qwen3 Transformers model with safetensors weights, a 1024-wide hidden
state and a 32768-token context. The official model card documents
`AutoModel`/`AutoTokenizer`, Transformers >=4.51.0 and last-token pooling.
Pooling and query instructions belong to the embedding service below, not the
model lifecycle manager.
The selected runtime is pinned to Transformers 4.57.6 and PyTorch 2.10.0;
native `Qwen3Model` imports were verified on Python 3.12/Linux.

Install optional model support before validating an installed artifact or loading
weights:

```bash
uv sync --locked --extra model-runtime
```

The normal installation includes `filelock` and `huggingface-hub`, but not
PyTorch/Transformers. Imports, lazy API startup and diagnostics of missing
artifacts do not require the heavy extra. Validation of an existing artifact
without that extra reports `runtime_unavailable`, not false availability.
Linux uses the official PyTorch CPU index; CUDA devices are accepted by settings
but require a separately provisioned compatible CUDA PyTorch environment.
The checked-in Linux CPU build cannot load onto CUDA.
Use the root setup guide's approved mirror procedure where public package access
is restricted; do not put registry credentials in configuration or the lockfile.

### Configuration and paths

The complete `EMBEDDING_MODEL_*` settings are listed in `.env.example`. Relative
artifact/cache paths resolve from the **repository root**, regardless of the
launch directory. Absolute mount paths are also supported. The artifact parent
is the controlled staging/locking root; its name selects one final directory.
Parent traversal, symlink components, filesystem-root destinations and caches
inside the final artifact are rejected. Use a trusted, non-world-writable model
volume and restrict write access to the provisioning identity. The root
`models/` contents are ignored except `.gitkeep`; binaries, cache and temporary
snapshots must never be committed.

There is no floating revision default. Set a 40-character lowercase immutable
commit SHA even for externally provisioned artifacts, so the manifest can be
checked against the expected identity. The example pins the revision linked
above; changing it is an explicit operator choice. Only the verified Qwen3
artifact, `transformers` runtime and full 1024 dimensions are supported.
The token setting (1..32768) records a limit for future consumers; it does not
implement truncation.

Library defaults keep downloads disabled and local-only mode enabled.
The development `.env.example` opts into background provisioning with
`EMBEDDING_MODEL_DOWNLOAD_ENABLED=true`,
`EMBEDDING_MODEL_LOCAL_FILES_ONLY=false`, and
`EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=true`. Copy these settings, including the
pinned revision, into `server/.env` to enable it. Contradictory settings fail
validation. `EMBEDDING_MODEL_DOWNLOAD_ENABLED` accepts `true`, `1`, and literal
quoted values such as `"true"` or `'true'`; `false`, `0`, and their quoted forms
disable downloads. Case differences and surrounding whitespace are accepted;
malformed and unknown values remain configuration errors. Downloads still
require the pinned revision and online mode. No access token is required or used
for this public repository.
Runtime validation/loading always uses local files, disables remote code and
loads only safetensors, never pickle weights.
On corporate networks, configure `REQUESTS_CA_BUNDLE` in `server/.env` to the
approved CA bundle used by Requests/Hugging Face (for example the Linux system
store `/etc/ssl/certs/ca-certificates.crt` when it contains the corporate CA).
Do not disable TLS verification. This setting is host-specific, not a model
credential. A failed background request reports `download_failed`; check trusted
CA configuration and connectivity before retrying startup or running `ensure`.

### Artifact installation and validation

The final directory contains `.marketplace-model.json` with schema version 1,
model ID, exact revision, runtime, expected dimensions, UTC download completion
time and the exact required file inventory: `config.json`,
`tokenizer_config.json`, `tokenizer.json`, `vocab.json`, `merges.txt`,
`model.safetensors`. External provisioning must supply the same manifest.
It is installation metadata, not a cryptographic attestation of weight contents.

Validation is offline: it checks manifest identity/schema, nonempty required
files, absence of an in-progress marker, symlink/path safety and native runtime
configuration/tokenizer compatibility without loading weights. Invalid
directories are preserved and downloads **do not replace them**. Inspect the
validation code, fix permissions, or explicitly move the invalid directory aside
before provisioning again. A revision change therefore also requires a distinct
deployment path or an explicit operator-managed replacement.

Acquisition uses the official `snapshot_download` client with an exact revision
and an explicit public endpoint. A deterministic sibling `filelock` coordinates
processes; availability is rechecked after locking. An owner-only unique staging
directory on the same filesystem receives the download and marker. Once complete,
its manifest is written, marker removed, artifact validated and files flushed,
then the directory is atomically renamed to its final path. Failure cleans up
only that call's proven staging directory, never other artifacts or abandoned
directories belonging to another process. Abrupt process termination may leave
an unpublished staging directory for operator inspection/removal.
The network work runs in a child process with a configurable total timeout
(1800 seconds by default); registry output is suppressed to avoid signed-URL or
credential leakage. Lock wait defaults to 60 seconds. Locks are released before
runtime loading. Shared/network filesystems must support advisory file locking
and same-filesystem atomic rename; provision separately if they do not.

### Lifecycle, diagnostics and registry

Weight loading stays lazy by default. The FastAPI lifespan composes with the
existing MCP lifespan and schedules artifact acquisition in a background worker
when downloading is allowed and `EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=true`
(the startup flag defaults to true). The API starts serving without waiting for
the download; it does not load model weights. Acquisition failures are logged
with a stable error code and retained in manager diagnostics, without stopping
the API. Set `EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false` for entirely manual
acquisition. Offline or download-disabled deployments never start this task.
Imports still never acquire a model. Internal consumers explicitly call
`await app.state.embedding_model_manager.load()`. Blocking operations run in a
worker thread and are serialized within the process. Eager startup
(`EMBEDDING_MODEL_LOAD_ON_STARTUP=true`) is **strict**: acquisition/loading errors
abort startup; eager mode does not also schedule background acquisition.
Shutdown waits for any acquisition to finish (bounded by the configured lock and
download timeouts), then unloads process-owned references without deleting files
or clearing caches owned by other runtimes. Each API worker has its own in-memory
model; budget RAM per worker.

`get_model_info()` is an operator/internal snapshot including local paths.
`readiness()` exposes only a stable state: `not_loaded`, `ready`,
`model_missing`, `download_disabled`, `offline`, `checking`, `downloading`,
`loading`, `unloading`, `invalid_artifact` or `failed`. `is_ready()` requires a
validated artifact and a loaded runtime. Neither a missing nor an unloaded model
changes general API liveness. There is no new public diagnostics or lifecycle
endpoint. Do not return the full operator snapshot to ordinary users.
Failures use fixed safe messages and stable codes; logs never include raw
third-party exception text, registry credentials, signed URLs or model contents.

`settings_for_active_model(session, deployment_settings)` is the explicit
registry adapter used by the indexing worker. API startup does not query the
database merely to select a model. If called, the active registry row selects
identity/revision/dimensions; deployment settings retain device, runtime,
download policy and the only approved destination. A different registry path,
provider/runtime or non-cosine metric is rejected. No active row leaves settings
unchanged. Non-secret preprocessing metadata may remain in the registry;
it is not interpreted as executable/runtime settings. Effective embedding
preprocessing is selected by the validated `EMBEDDING_SERVICE_*` settings.
The manifest is checked against those effective settings before use. Construct
a manager from the resolved settings explicitly; a database change does not
silently reload an existing process.

### Operator commands and deployment

Run from `server/`:

```bash
uv run --no-sync python -m app.semantic_index.model_runtime.cli status
uv run --no-sync python -m app.semantic_index.model_runtime.cli validate
uv run --no-sync python -m app.semantic_index.model_runtime.cli ensure
uv run --no-sync python -m app.semantic_index.model_runtime.cli load-smoke-test
```

`status` reports offline validation and returns zero even when unavailable;
`validate` returns nonzero for invalid/missing artifacts. `ensure` obeys download
policy and returns nonzero on failure. `load-smoke-test` requires a valid local
artifact, loads/unloads it without network acquisition or embedding generation.
These are trusted local operator commands and intentionally include local paths.

The real-model test is skipped in ordinary CI. After explicit local provisioning,
run:

```bash
EMBEDDING_MODEL_REAL_SMOKE=1 uv run --no-sync pytest \
  tests/semantic_index/model_runtime/test_embedding_model_runtime.py::test_real_model_smoke -q
```

No Docker/Compose configuration exists to extend. For an externally managed
container, mount a persistent model directory at an absolute configured path;
provision it once before starting read-only application replicas. Recommended
production mode is pre-provisioned artifacts, downloads disabled, local-only
enabled, and either lazy loading or strict eager loading according to memory and
readiness requirements. A writable shared volume is needed only for controlled
provisioning. Per-process runtimes do not share model memory.

The embedding service below supplies document/query encoding, query instructions,
pooling and normalization. The vector-store adapter below supplies persistence.
The durable indexing worker below supplies semantic text construction and
indexing. Hybrid retrieval and API integration are documented below. Model runtime components do not
change the database schema.

## Semantic vector store (Qdrant)

`app/semantic_index/vector_store/contracts.py` defines `SemanticVectorStore`, the
async application boundary for collection validation/provisioning, upsert, search,
bounded retrieval, entity/point deletion, scrolling and readiness. Callers use
Pydantic application contracts, never Qdrant client/filter/transport models.
`QdrantVectorStore` uses **qdrant-client 1.20.0** and requires Qdrant's native
collection metadata support. Use a patched Qdrant version and qualify the exact
deployment before enabling semantic search. Collections without these compatibility markers are not
automatically adopted. There is no collection-deletion method or CLI command.

### Configuration and lifecycle

Copy the `QDRANT_*` examples from `.env.example` and supply an independently managed
endpoint. The repository has no Docker/Compose deployment to extend. Run a pinned Qdrant service with persistent storage and expose its ports only to
application processes. For local unauthenticated development, use `http://127.0.0.1:6333`.
For production, use HTTPS, provision a Qdrant API key through the environment/secret
manager, restrict network access and configure the platform's trusted CA store.
TLS verification cannot be disabled, and an API key requires HTTPS. Remote HTTP
endpoints are rejected; anonymous HTTP is restricted to loopback in development.
Remote production endpoints require a nonblank API key.
The URL determines HTTPS; no conflicting `QDRANT_HTTPS` switch is needed.

An absent `QDRANT_URL` leaves this optional capability unconfigured. An explicitly
empty/invalid URL or unsupported backend fails configuration. FastAPI constructs
one client/store in its existing lifespan and closes it on shutdown, including
startup failures. Construction/import does not contact Qdrant or load/download
model weights. Future worker processes can independently call
`create_vector_store(settings, embedding_service_info)`; FastAPI callers use
`VectorStoreDependency`. A missing capability raises a typed configuration error.

The model ID, pinned revision, dimension, mandatory cosine normalization and
effective preprocessing version come from `EmbeddingService.get_info()`, not
duplicate Qdrant environment settings. Unpinned revisions are rejected. Recompose
the store when changing the active vector recipe; do not reuse an adapter for a
different model space.

Defaults: creation disabled, destructive administration disabled, REST transport,
gRPC port 6334, request timeout 10s, HTTP connection timeout 5s, whole-operation
deadline 30s, collection-preparation deadline 180s
(`QDRANT_COLLECTION_TIMEOUT_SECONDS`), three attempts and exponential backoff starting at 0.1s. With gRPC,
request deadlines and channel connection policy apply (gRPC's minimum connect
timeout is not an HTTP-style exact connection-phase deadline); the whole-operation
deadline still bounds waiting. No performance advantage is assumed.
Limits: 1024 points per application operation, 128 per upsert request, search
default 10/maximum 100, scroll maximum 250 (default page 100). Explicit request
limits override the configured search default. Configuration rejects inconsistent
limits. `write_wait=true` requires completed writes; false returns accepted
operation statuses without claiming completion.

### Identity, payloads and compatibility

Collection names contain a sanitized bounded model slug plus a SHA256-derived
128-bit suffix over the full compatibility identity: prefix, model ID, revision,
dimensions, cosine distance, normalization, effective preprocessing version and
collection schema `v1`. Full markers are also stored in collection metadata and
validated alongside vector configuration and payload index types.
`ensure_collection` alone may create the expected collection when
`QDRANT_CREATE_COLLECTIONS=true`; it may safely fill missing indexes on a compatible
existing collection. It never deletes/recreates/adopts incompatible collections.
Search, writes, status and readiness validate without creating or repairing.
API background startup prepares the configured collection automatically. Operators
can also provision explicitly before serving vector operations:

```bash
cd server
uv run --no-sync python -m app.semantic_index.vector_store.cli status
QDRANT_CREATE_COLLECTIONS=true uv run --no-sync python -m app.semantic_index.vector_store.cli ensure-collection
uv run --no-sync python -m app.semantic_index.vector_store.cli validate-collection
```

All commands print sanitized JSON and return nonzero for unavailable/incompatible
collections. Status and validation are read-only; validation reports actual
dimensions/metric and missing/incompatible indexes. No database access is required.

One entity's `core` and `context` are separate points and separate search hits.
Point IDs are canonical UUIDv5 with namespace
`8de962ea-3cc5-5d6f-b7b5-66fddca89088` over ASCII compact JSON:
`["marketplace-semantic-point-v1",entity_type,entity_id,embedding_type,model_id,model_revision,preprocessing_version]`.
Entity IDs are positive signed-64-bit integers, matching Marketplace identity.
Content hashes and text do not affect IDs: reindexing replaces the same point's
vector and payload atomically. All input records are validated before the first
write; vectors must already be finite, nonzero and unit-normalized within `1e-5`.
The adapter never repairs vectors or decides whether re-embedding is necessary.

Payloads include entity/representation identity, model/revision, dimensions,
normalization, preprocessing/builder versions, builder ID, SHA256 content hash,
source/indexing timestamps, payload schema and `is_deleted=false`. Timestamps are
timezone-aware UTC ISO8601 strings (`+00:00`). Extra metadata is limited to
`domain_id` (positive signed-64-bit integer), `status` and `classification`
(trimmed, nonempty strings up to 128 characters). Unknown/reserved keys, nested
objects and lists are rejected, not stringified. No embedded text, descriptions,
definitions, complete entity records, relationship lists, approval comments,
owner details or credentials are stored.

Required keyword indexes: `entity_type`, `embedding_type`, `status`,
`classification`, `model_id`, `model_revision`, `preprocessing_version`,
`builder_version`, `content_hash`; integer indexes: `entity_id`, `domain_id`;
boolean index: `is_deleted`.

### Operations, failures and consistency

Filters support allowlisted `equals`, `not_equals`, `in`, `not_in` and `exists`,
with bounded scalar lists and logical AND between fields. An entity exclusion
pairs type and ID (never ID alone). Normal search/scroll excludes tombstones.
Compatibility is enforced by collection identity/configuration, not merely caller
filters. Core/context results are not fused. Scores/order are preserved; required
payload/identity fields and any requested vectors are validated as untrusted
external data. One malformed hit fails the whole response with `vector_output_invalid`.
Vectors are omitted by default. `include_payload=false` suppresses optional
metadata, not required identity/hash/model fields needed to interpret a hit;
the adapter still requests payload internally for validation.

Deletion is **hard deletion** of derived points by explicit bounded UUIDs, or
required entity type+ID with optional embedding/model restrictions. Mismatched
model restrictions fail closed. Repeated deletion is idempotent. Retrieval omits
absent IDs. Scroll cursors are bounded, opaque versioned offsets scoped to the
same collection, filters and output options/page size. They are not authorization
tokens; callers must reapply authoritative access rules on every request.

The adapter owns bounded retries for transient connection/timeouts, throttling
and service unavailability only. Validation, auth, incompatible collections and
missing collections are not retried. The deadline covers validation, all batches
and backoff. Typed errors expose fixed safe codes/messages and, for a failed
upsert, the zero-based failed batch and count previously acknowledged/submitted.
A timed-out batch may already have reached Qdrant; deterministic retries and
reconciliation resolve that uncertainty. Do not layer unbounded retries above it.
Logs contain operation/collection/attempt/timing/error codes, never vectors,
payloads, source text or API keys.

Write results contain requested/submitted counts, wait policy, completion state,
operation IDs and statuses. Filter deletion returns unknown counts (`null`), not
an invented deleted-entity count. The adapter never updates PostgreSQL semantic records
and provides no distributed transaction. Future workers update index status only
after their selected write-consistency condition and reconcile partial outcomes.
Payloads are derived hints, never authoritative entity state or authorization.
No public search/ingestion endpoints are provided by this adapter.

### Validation against a real service

Ordinary tests use a fake async client and require no Qdrant. To run the opt-in
contract/similarity suite, supply an **isolated test service**, not production:

```bash
QDRANT_TEST_URL=http://127.0.0.1:6333 \
QDRANT_TEST_GRPC_PORT=6334 QDRANT_TEST_PREFIX=test_vectors \
uv run --no-sync pytest tests/semantic_index/vector_store/test_vector_store.py tests/semantic_index/vector_store/test_vector_store_integration.py -q
```

Both REST and gRPC are exercised. Tests require a bounded `test_` prefix, add a
unique suffix, refuse a pre-existing collection, and guard cleanup to that exact
test collection. Deterministic three-dimensional vectors check ordering, separate
core/context hits, filters, CRUD, cursors, native markers/indexes and incompatibility;
they do not download Qwen or claim semantic quality. No database migration is
needed.

## Hybrid retrieval

`app/semantic_index/retrieval/` provides the async `RetrievalService` protocol:
`search(request, context)`, `find_related(request, context)`, `get_info()` and
`is_ready()`. Contracts are immutable Pydantic models and never expose SQLAlchemy
sessions, Qdrant clients, tensors, raw vectors or unrestricted filters.
The existing embedding/vector services are injected; no model is downloaded or
loaded at import. Keyword-only retrieval requires neither provider.

### Flow and authoritative visibility

```text
Authenticated user -> immutable server-created context -> normalize and plan
  -> parallel query embedding/vector search + approved-field PostgreSQL keywords
  -> authorized batch load -> primary weighted rank fusion -> bounded top seeds
  -> curated depth-one links -> final PostgreSQL entity/edge snapshot
  -> recompute current boosts -> deterministic ordering -> bounded page
```

For example, customer-churn wording can produce Customer 360 context and Customer
Retention Analysis core hits plus a keyword term match. Primary fusion selects
the seeds; only their stored, approved product/term/Use Case links can introduce
related candidates. PostgreSQL then supplies the current name, definition, domain and
lifecycle for every returned entity. Vector payloads are never presentation or
authorization evidence. Core and context remain separate votes/explanations.

Context is built from `CurrentUser`; clients cannot submit authorization fields.
Existing glossary `restrict_to_visible` policy is reused: Public glossaries and
their draft terms are readable by all signed-in people; Private requires glossary
ownership, exact-domain governance responsibility or administrator rights.
Independent agent credentials retain their own domain scope and explicit grants.
Governance responsibilities also permit reading private glossaries in that exact domain. Trusted internal callers may further narrow allowed entity types
and domain IDs; empty intersections return nothing. Every database stage
revalidates the principal. Published Business terms are loaded from immutable
published revisions, never the draft row projection. Default discovery includes
published products, active Use Cases and nonarchived published terms. Server-only
draft/archive settings can broaden lifecycle coverage subject to the same
existing read policy; vectors cannot discover unpublished content not indexed
by the worker, while keyword retrieval can.

These three models have no authoritative classification or tenancy fields.
Classification filters/contexts are rejected rather than trusting payload values;
non-null tenants are not accepted by the context schema. Missing domain rows
are excluded by authoritative joins. No owner names, profiles, approval content,
access requests, DUCs or technical Assets are searched.

Before graph expansion, hidden/stale candidates are removed and source ranks
compacted so hidden hits cannot contribute a visible ranking vote. Final
summaries and current edges are reread in one PostgreSQL snapshot; paths whose seeds
or targets no longer qualify disappear. A response is consistent with that final
snapshot, not a promise that metadata cannot change after the transaction ends.
Normal users receive no candidate counts, numeric score breakdowns or stage
timings. Authorized administrators receive bounded diagnostics; counts mean
**authorized candidates considered**, never all possible catalog matches.

### Normalization, keyword strategy and bounds

Normalization converts line endings, trims and collapses incidental whitespace
outside double quotes, preserves quoted spacing, Unicode, case, acronyms and
Dutch/English wording, and hashes the normalized query with SHA-256. It performs
no translation, stemming, stop-word removal, synonym rewriting, natural-language
filter inference or LLM calls. Queries are never logged.

There are no existing PostgreSQL full-text indexes. Instead of introducing an
unreviewed full-text schema/stop-word policy, the keyword source reuses existing
escaped, parameterized search conventions and approved synonym-property names.
Each entity type first materializes an ID-ordered, authorization-filtered window
of at most `RETRIEVAL_KEYWORD_SCAN_LIMIT` rows (default 5000). Only then are exact
name, exact synonym/abbreviation, name prefix, whole-query phrase and at most 16
distinct token-overlap predicates evaluated. Product definition, Use Case
description/objective/expected value, published term definition and glossary
name are approved fields. Only the best bounded global keyword list is retained.

This is an intentionally incomplete bounded catalog window, **not PostgreSQL full-text
search**. Rows beyond the window may be missed. Shared string types preserve
the column's case/accent rules using deterministic normalized pattern operands;
there is no
natural-language relevance calibration or language-specific stemming. Full-text
minimum token sizes and stop-word settings do not apply because full-text search
is not used. HTML markup may affect keyword matching, but summaries are plain text.
Large catalogs should evaluate a focused full-text migration or another bounded
keyword indexing design before treating this fallback as exhaustive. No schema
changes or migrations are added in this retrieval phase.

All stages have explicit output limits. PostgreSQL retrieval queries temporarily
apply their transaction-local `statement_timeout`, restoring the previous setting
afterward; thread-owned sessions are safely drained on
cancellation, so cancellation can wait for a bounded running SQL statement.
The asyncio overall/stage deadlines cancel vector tasks and join structured
concurrency. Driver connection establishment and already-running synchronous
model inference remain subject to underlying driver/model cleanup bounds; this
is not an OS hard-kill deadline.

### Fusion, relationships and degradation

Primary evidence uses weighted Reciprocal Rank Fusion:
`weight / (RRF_K + rank)`, independently for core, context and keyword. Raw cosine
and keyword relevance are retained internally, not compared as calibrated scores.
Each entity type/ID receives at most one vote per source. Current exact name or
synonym matches receive one bounded boost; an explicitly requested matching
domain receives a separate boost. Relationship contribution is the strongest
approved path weight discounted by seed rank, never an unlimited sum of paths.
Default associations weigh 1; published term predicates with active types weigh
0.8, further multiplied by the configured relationship weight (default 0.35).
All settings contribute to a deterministic `rrf-v1-<hash>` policy version.

Tie-breaking uses final score, exact-match strength, independent source count,
best primary rank, current normalized name and entity type/ID. Scores are ranking
values, **not probabilities**. Fixed explanations distinguish core description,
context, approved keyword text, exact name/synonym, requested domain and curated
links. They never quote a query or claim an unsupported semantic fact.

Supported edges are stored DataProductUseCase discovery associations (not DUC
approval), published DataProductBusinessTerm assertions, UseCaseBusinessTerm
associations, and published BusinessTermRelationship assertions with active
RelationshipTypes. Directions are preserved. Association keys are
`data_product_use_case`, `data_product_business_term`, `use_case_business_term`;
term predicates use `business_term:<key>`. Relationship-type filters only match
these approved categories/predicates. No inferred, suggested or recursive edges
are used. Seeds, paths per seed, total paths and evidence per candidate are capped;
equivalent evidence is deduplicated. `find_related` uses no embeddings.

Hybrid mode can degrade only when exactly one primary source fails transiently
and the other succeeds. It returns `degraded=true` and a fixed warning code.
Both-source failures and selected single-source failures fail the operation.
Configuration/incompatible collections, authorization, relationship and final
load failures never silently degrade. A missing optional vector configuration is
a configuration error in hybrid/vector mode; select keyword-only explicitly.
Adapters own their narrow retry policies; retrieval adds no retry loop.

### HTTP and diagnostics

Routes follow the existing unprefixed, snake_case API convention:

```http
POST /semantic-search
GET /entities/{entity_type}/{entity_id}/related
```

Example authenticated search body:

```json
{
  "query": "Find data for predicting policy renewal",
  "entity_types": ["data_product", "use_case", "business_term"],
  "search_mode": "hybrid",
  "include_relationship_expansion": true,
  "limit": 10
}
```

Metadata filters apply in every mode; request bodies cannot set scoring weights,
embedding instructions, authorization or arbitrary filters. Related requests
accept bounded `target_entity_types`, `relationship_types` and `limit` query
parameters. Missing/unreadable related sources use the same safe error. Typed
errors map to 422 input, 404 unreadable/missing source, 504 timeout or 503 dependency
failure. No generic embedding endpoint or new public health route is added.
Use generated OpenAPI contracts for future client integration; no frontend or
handwritten duplicate client types are added here.

```bash
# Explicit safe synthetic context; no DB/model/Qdrant required.
uv run python -m app.semantic_index.retrieval.cli status --synthetic
uv run python -m app.semantic_index.retrieval.cli search --synthetic --query "customer churn" --mode hybrid
# Real search requires an explicit existing administrator ID and provisioned providers.
uv run python -m app.semantic_index.retrieval.cli status
uv run python -m app.semantic_index.retrieval.cli search --principal-id 1 --query "customer churn" --mode hybrid
uv run python -m app.semantic_index.retrieval.evaluation run
```

Status checks are read-only and perform no user query or inference; vector
availability requires compatible loaded embedding and ready collection state.
An unloaded lazy model can report not-ready even though the first search can load
it. CLI production composition reuses the worker's existing provisioned-provider
factory and never downloads. CLI exits 0 on success, 1 on safe dependency/policy
failure and 2 on invalid arguments.

### Settings and offline evaluation

All `RETRIEVAL_*` variables are listed in `.env.example`. Defaults are mode hybrid;
limit 10/max 50; offset max 500; query max 2000; vector limit 50 **per embedding
kind**; keyword limit 50; primary/final fusion window 75; seeds 10; paths 30 total
and 10 per seed; depth 1. Offset applies to the bounded final fusion window, not
the entire catalog. RRF K=60; core/context/keyword weights=1; relationship=0.35;
exact name=0.30, synonym=0.20, domain=0.10; minimum score=0. Overall deadline is 5s
and stage deadline 4s. Expansion defaults on; draft/archive inclusion defaults off.
Limits and weights are validated and server-controlled. There is no result cache.

`tests/fixtures/retrieval-evaluation.json` contains seven approved synthetic
English/Dutch/visibility cases, graded relevance and explicit hidden entities.
The offline command compares keyword-only, vector-only, hybrid and hybrid with
relationships, writes `test-results/retrieval-evaluation.json` (ignored test
artifact), and reports Recall@10, exponential-gain nDCG@10, reciprocal rank,
unauthorized leakage, empty rate and measured stage/end-to-end latencies.
Cases without positive expected results are excluded from relevance means and
counted transparently; every case participates in leakage/empty-rate metrics.
Synthetic token-hash vectors test plumbing, **not Qwen or production quality**.
Do not interpret high recall on this tiny bounded dataset as a quality claim.

```bash
EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false uv run --no-sync pytest tests/semantic_index/retrieval/test_retrieval.py -q
DB_NAME=marketplace_test EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false \
uv run --no-sync pytest tests/semantic_index/retrieval/test_retrieval_mysql.py -q
DB_NAME=marketplace_test EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false \
QDRANT_TEST_URL=http://127.0.0.1:6333 QDRANT_TEST_GRPC_PORT=6334 \
QDRANT_TEST_PREFIX=test_retrieval \
uv run --no-sync pytest tests/semantic_index/retrieval/test_retrieval_integration.py -q
```

Run database tests sequentially on an isolated migrated PostgreSQL 16+ database. Real
Qdrant tests use unique test-only collections, refuse existing collections and
clean only their own collection. Ordinary tests never download/load Qwen.
Performance evidence includes stage timings and fixed batch-loading query counts,
not unstable CI timing thresholds. Logs contain aggregate outcomes/stage timings
and safe codes, never queries, vectors, payloads, private entity IDs or profiles.

Future candidate sources should emit bounded typed evidence, share canonical
authorized filters, and pass final loading, leakage, fusion and degradation tests.
Any future reranker needs explicit evaluation and a new scoring version after
authorization; it must not bypass final visibility. Full-text indexing, real-model
quality evaluation, FastMCP tools, reranking, conversational features and frontend
integration remain separate work.

## Durable semantic indexing worker

The worker in `app/semantic_index/indexing/` consumes the
existing singular `semantic_index_job` PostgreSQL queue. Indexing is off by default.
Configure the vector store and embedding provider, then set `SEMANTIC_INDEXING_ENABLED=true`.
With configured providers, it prepares and starts inside FastAPI with hourly idle polling;
external supervision remains available. It never reindexes everything on startup
and adds no public endpoints, search fusion or UI.
Normal operation reuses the existing Qwen embedding factory and Qdrant adapter;
it does not introduce another model runtime or download implementation.

### Processing and consistency

```text
Claim bounded jobs in PostgreSQL (commit)
  -> acquire per-entity execution lease
  -> load eligible metadata and deterministic representations (close transaction)
  -> compare hashes and embed changed representations (no SQL transaction)
  -> revalidate source and persist PENDING vector intent (commit)
  -> idempotent vector upsert (no SQL transaction)
  -> revalidate source, mark INDEXED and complete job together (commit)
```

Queue claims and recovery use `READ COMMITTED` with `FOR UPDATE SKIP LOCKED`.
Source revalidation uses locking reads in short ordinary transactions.
A separate autocommit connection holds a PostgreSQL
entity advisory lock across inference/network calls; no SQL transaction remains
open during these calls. Pool sizing must allow one lease connection per active
processor, plus queue and short metadata transactions.

The worker checks worker ID and claim timestamp before changing a claimed job.
Matching indexed hashes are skipped only when exact model, preprocessing,
collection and point identity also match. Existing shared deterministic UUID
identity includes entity type/ID, embedding kind, model ID/revision and
preprocessing version. Upserts precede INDEXED state; committed PENDING intents
retain exact point/collection scope for crash recovery. The PostgreSQL baseline
includes nullable scope fields without inventing a historical backfill. Legacy
vectors lacking that scope fail explicitly: inspect
their original collection/recipe and repair scope or perform a reviewed cleanup
before retrying. Never guess a collection from the current active model.

Deletion and newly ineligible/missing entities remove all recorded historical
points and mark records deleted. Missing collections are already absent.
Old model revisions remain separate; they are marked stale, not automatically
dropped. Source changes during processing reschedule the job rather than
finalizing stale content. Failed own write intents become failed/stale records.
PostgreSQL and Qdrant have no distributed transaction: a lost lease connection during
an external write can leave an uncertain vector outcome. Deterministic retries
and explicit reconciliation remain necessary; these derived vectors are never
authorization evidence.

### Representation contract

`MarketplaceRepresentationBuilder` implements the shared builder protocol and
dispatches the three existing entity models:

| Entity | Eligibility | Core |
|---|---|---|
| Data product | Published | Name and available definition |
| Business term | Nonarchived, published revision, Public glossary | Published name/definition and allowlisted synonym/abbreviation properties |
| Use Case | Active | Name, available description, business objective and expected value |

Context contains the entity name, domain/glossary where available and a bounded,
sorted selection of explicitly stored eligible product, term and Use Case links.
Published term relationships require an active relationship type. Private glossary
terms are excluded from every representation, including related product and Use Case
context. Reindex all three entity types after deploying this privacy correction to
remove existing private vectors and rebuild their related context; code deployment
alone does not erase old vectors. Working drafts, unpublished related entities, owners, personal profiles,
DUCs, access requests, technical assets and arbitrary properties are excluded.
Absent product purpose/classification fields are not invented. Empty values are
omitted. HTML becomes plain text, script/style contents are suppressed, whitespace
and line endings normalized, Unicode retained and text deterministically capped
by both the configured character limit and the existing 65,535-byte UTF-8
representation policy. PostgreSQL TEXT itself does not impose that legacy size
limit. A partial trailing code point is omitted. This single
final text is hashed, embedded and stored; concatenated multibyte source fields
remain within the versioned representation budget.
SHA-256 covers canonical normalized text, entity/kind, allowlisted filter metadata,
configured bounds and
`marketplace-representation-v2`. Version 2 adds the UTF-8 byte bound; enqueue
`reindex-all` after upgrading so existing version-1 hashes are rebuilt.
Change that format version when changing the
representation recipe. Conservative source fingerprints/timestamps also include
bounded queried context candidates, so concurrent metadata changes can cause a
safe extra retry even when a candidate falls outside the final text budget.

To support another entity, extend the dispatch and eligibility/content queries,
keep the builder protocol and hash contract, and add publication, privacy,
ordering, bounds and freshness tests. Providers continue to implement the
existing `EmbeddingService` and `SemanticVectorStore` contracts.

### Running and administration

Run from `server/` in the configured backend environment, after applying Alembic
migrations, configuring an active compatible model registry row, provisioning
the pinned local model artifact and explicitly provisioning the Qdrant collection
using the vector-store CLI above. Startup health checks inspect these resources;
they do not create collections, download artifacts or load weights. First actual
embedding loads the model lazily.

```bash
# Optional standalone continuous worker (set SEMANTIC_BACKGROUND_ENABLED=false on the API):
SEMANTIC_INDEXING_ENABLED=true uv run python -m app.semantic_index.indexing.worker
# Equivalent CLI entry point; --once processes at most one bounded claim batch.
SEMANTIC_INDEXING_ENABLED=true uv run python -m app.semantic_index.indexing.cli worker --once
SEMANTIC_INDEXING_ENABLED=true uv run python -m app.semantic_index.indexing.cli health
uv run python -m app.semantic_index.indexing.cli status
uv run python -m app.semantic_index.indexing.cli reindex-entity data_product 42 --embedding-type core
uv run python -m app.semantic_index.indexing.cli reindex-all --entity-type business_term --page-size 100 --dry-run
uv run python -m app.semantic_index.indexing.cli reindex-stale --page-size 100 --dry-run
uv run python -m app.semantic_index.indexing.cli retry-failed --limit 100 --created-after 2026-01-01 --dry-run
uv run python -m app.semantic_index.indexing.cli recover-abandoned
```

### Developer startup and operational quick reference

The development `.env.example` documents semantic indexing settings. Configure the
hosted embedding provider or a pinned Qwen revision and local model files, and set
`QDRANT_URL=http://127.0.0.1:6333`, preserving database credentials and encryption keys.
Set `SEMANTIC_INDEXING_ENABLED=true` to enable indexing and enqueue catalogue changes.
For Linux x86-64, use the [local Qdrant setup](../docs/semantic-indexing.md#configure-a-local-vector-store)
outside the checkout. Keep it running on loopback before provisioning.
For ongoing local use, run it as a persistent user service with storage outside
the checkout.
After installing the model-runtime extra and applying migrations, run:

```bash
uv run --no-sync python -m scripts.provision_semantic_index
uv run --no-sync python -m app.semantic_index.indexing.cli health
uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100
# Start the API; enabled background indexing starts automatically.
uv run --no-sync uvicorn app.main:app --reload
```

The explicit provisioning command acquires or validates the pinned artifact,
creates or validates its compatible Qdrant collection, then registers and activates
the configured model in a transaction. Repeated runs reuse the same model row and
collection. Conflicting stored path, runtime, dimensions or distance metric are
rejected instead of rewritten. Provisioning never enqueues jobs or loads weights;
the API-hosted background worker loads shared weights lazily when processing initial jobs.
Collection creation remains disabled for ordinary search/write operations; API
startup preparation is allowed to create the configured compatible collection.
Administrators can also use the compact **Settings → Semantic services →
Enable semantic indexing** dialog to prepare an already configured model and
start the existing supervised worker. This explicit preparation is allowed to create
the compatible collection; it does not download local weights, delete vectors or
enqueue a rebuild. See [administrator setup](../docs/semantic-indexing.md#administrator-settings)
for configuration, confirmation and observed-readiness behavior.

When `SEMANTIC_INDEXING_ENABLED=true`, API startup prepares the configured model
and runs semantic indexing in-process. It shares the API embedding service, drains due queued jobs immediately,
then checks hourly when idle (`SEMANTIC_BACKGROUND_INTERVAL_SECONDS=3600`, range
1–86,400). Existing queue fencing, model/collection validation, retry handling and
worker heartbeats are reused. Startup creates or repairs the compatible collection
and registers the model only if none is active, under the same lease as administrator
preparation. It never switches an active model, downloads local weights or enqueues
a full rebuild. Missing model or vector endpoints appear as unconfigured in
Settings and do not trigger periodic retries. Operational failures of a
configured service remain visible and retry after at most 30 seconds.
Azure defaults `QDRANT_URL` to its bundled loopback service, while preserving explicit
endpoints and opt-outs. No Settings action is required for a configured deployment.
Indexing and searches share embedding capacity; use standalone workers when
independent scaling or resource/failure isolation matters.

For externally managed workers, set `SEMANTIC_BACKGROUND_ENABLED=false` on the API.
Standalone CLI workers retain continuous two-second idle polling. With this opt-out,
the Azure launcher retains its separately supervised worker and 30-second restart
delay. With background mode enabled, it does not launch a redundant child.
Settings can provision the model, show heartbeats and retry background startup.

On the configured local host, `marketplace-qdrant.service` and
`marketplace-semantic-worker.service` are enabled user systemd units. Inspect them
with `systemctl --user status marketplace-qdrant marketplace-semantic-worker` and
read indexing logs with `journalctl --user -u marketplace-semantic-worker`.
After changing `.env`, restart the worker with
`systemctl --user restart marketplace-semantic-worker`; restart the development
API separately so it reads the new settings too. User services start with the
user session; these local units do not configure system-wide boot services.

The commands below run from `server/`. First configure `.env` with an existing
PostgreSQL database, an approved immutable model revision/path, the optional model
runtime dependencies and `QDRANT_URL` for a separately provisioned Qdrant service.
There is no worker Compose service. The provisioning command above handles
registry activation; advanced callers can configure a compatible row using
`create_model_configuration` and
`activate_model_configuration` in `app.semantic_index.repository`, within one
explicit caller-owned transaction. The Qwen row must use provider `transformers`,
cosine distance, native dimensions 1024 and the same pinned revision and approved
path as the local artifact. Activating a row neither downloads a model nor
enqueues a reindex. Do not mix vectors from different model revisions.

1. Apply migrations: `uv run --no-sync alembic upgrade head`.
2. Provision/validate the pinned artifact using the local model lifecycle
   commands above; configure and activate its registry row.
3. Provision the expected collection explicitly:
   `QDRANT_CREATE_COLLECTIONS=true uv run --no-sync python -m app.semantic_index.vector_store.cli ensure-collection`.
4. Start the development API independently:
   `uv run --no-sync uvicorn app.main:app --reload --no-access-log`.
5. Enabled indexing now runs in the API background with hourly idle polling.
   The commands below remain available for diagnostics and optional external
   supervision. Standalone worker logs go to standard error. API shutdown or
   standalone SIGINT/SIGTERM stops claiming and drains/cancels the current batch;
   interrupted jobs remain recoverable.

| Operation | Command |
|---|---|
| Check prerequisites without inference | `SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.cli health` |
| Start the continuous worker | `SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.worker` |
| Preview initial indexing | `uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100 --dry-run` |
| Enqueue initial indexing or a new model revision | `uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100` |
| Reindex one existing entity (replace 42 with its ID) | `uv run --no-sync python -m app.semantic_index.indexing.cli reindex-entity data_product 42` |
| Inspect aggregate states | `uv run --no-sync python -m app.semantic_index.indexing.cli status` |
| Preview retries after diagnosing failures | `uv run --no-sync python -m app.semantic_index.indexing.cli retry-failed --limit 100 --dry-run` |
| Retry reviewed failures | `uv run --no-sync python -m app.semantic_index.indexing.cli retry-failed --limit 100` |
| Recover expired abandoned claims | `uv run --no-sync python -m app.semantic_index.indexing.cli recover-abandoned` |

Enqueueing does not require enabling the worker and never performs inference.
`--help` documents the actual filters and limits. Health exits 1 for a missing
active model or unavailable/misconfigured providers, rather than reporting
successful readiness. Tests exercise successful fake health and one-shot worker
execution against isolated PostgreSQL; neither validates real-model retrieval quality.

Remove `--dry-run` to enqueue. Mass operations use keyset pages, not inference.
Reindex commands accept repeated `--embedding-type core|context`; mass commands
accept `--entity-type`. Retry-failed accepts `--model-revision`: this filters
existing index-record scope, not historical execution identity, since jobs are
not model-pinned. It creates auditable replacement jobs and supersedes failed
originals; cancelled/superseded jobs are never retried. Pending covering work is
preserved. Status reports aggregate counts and oldest pending time. Success
returns exit 0, configuration/health/database failures 1, invalid CLI syntax 2.
Continuous mode retries classified transient queue faults; `--once` reports them
as failure. A successful batch invocation means dispatch finished, not that every
job succeeded: inspect status and sanitized per-job diagnostics.

Explicit `worker --fake` and `health --fake` use deterministic normalized
SHA-256 vectors and collection-scoped in-memory stores. They require
`ENV=development|test`, a database ending `_dev|_test`, and an active registry row
with provider `fake` and model ID `test/fake`. They never silently substitute for
production providers and do not provision registry rows. Fake vectors disappear
on exit; these fakes test worker operations, not semantic quality or search.

### Retries, recovery and settings

Attempts increment at claim, not again on failure. Classified transient embedding,
vector and PostgreSQL errors use capped exponential backoff with equal jitter
([half the capped delay, capped delay]); permanent validation/model/auth errors
fail without retry. Exhausted attempts fail terminally. Periodic bounded recovery
only reschedules expired claims without a live entity execution lock and clears
their old claim metadata. SIGINT/SIGTERM stop new claims and allow in-flight jobs
a grace period, then cancel; incomplete claims remain recoverable. Synchronous
inference/threaded transactions are drained safely: the grace period is not an
OS hard-kill deadline.

All settings are listed in `.env.example`. Defaults:

| Setting (prefix `SEMANTIC_`) | Default |
|---|---|
| `INDEXING_ENABLED` / `WORKER_ID` | false / generated hostname, PID and random suffix |
| `WORKER_BATCH_SIZE` / `WORKER_CONCURRENCY` | 10 / 1 (maximum 100 / 8; concurrency <= batch) |
| `WORKER_POLL_INTERVAL_SECONDS` / `WORKER_MAX_ATTEMPTS` | 2 / 5 |
| `WORKER_CLAIM_TIMEOUT_SECONDS` / `WORKER_SHUTDOWN_TIMEOUT_SECONDS` | 900 / 30 |
| `WORKER_RETRY_BASE_SECONDS` / `WORKER_RETRY_MAX_SECONDS` / `WORKER_RETRY_JITTER` | 5 / 900 / true |
| `REPRESENTATION_MAX_CHARACTERS` / `CONTEXT_MAX_RELATED_ENTITIES` | 12000 / 25 |
| `EMBEDDING_BATCH_SIZE` | 8 (maximum 32) |

Entity scope/history and pending deduplication reads reject more than 1000 rows
instead of loading unlimited history. Structured logs record job/worker/entity,
attempts, timings and safe codes, never source text, vectors or provider errors.
A narrow injectable metrics hook records claims, skips, writes, outcomes,
recovery and durations without adding a telemetry dependency.

`SemanticIndexEnqueuer` never commits: callers enqueue in their metadata
transaction. When indexing is enabled, catalogue write services also enqueue
publication, archive/restore, update, association, privacy and deletion changes,
including directly affected context. Glossary/domain fan-out uses paginated reads;
all jobs commit or roll back with metadata. Privacy refreshes rebuild current
eligibility; actual deletion requests cleanup before associations disappear.
See [semantic freshness coverage](../docs/semantic-indexing.md#freshness-is-asynchronous).
Historical records and writes performed with indexing disabled still require an
administrative reindex. No Docker/Compose infrastructure is introduced.

### Trigger coverage and troubleshooting

`SEMANTIC_INDEXING_ENABLED=true` enables API-hosted hourly background processing
unless `SEMANTIC_BACKGROUND_ENABLED=false`; it does not automatically add missing write hooks:

| Mutation path | Current integration |
|---|---|
| Use Case-business-term association edits through `link_business_terms` | Both changed endpoints' context jobs, in the caller's transaction |
| Manual reindex commands | Durable paginated jobs, no inference in the CLI |
| Product, term and Use Case content/lifecycle create/update/delete | Enqueuer helpers exist; automatic service/seed/import hooks are not wired |
| Product-term, product-Use Case and term-term relationship publication/removal | Direct endpoint invalidation helper exists; automatic hooks are not wired |
| Domain/glossary rename, visibility changes and cascading deletion | Paginated helpers exist; automatic callers and cascade cleanup are not wired |
| Model activation | Explicit reindex required |

Consequently this is an operational **manual-indexing capability**, not yet a
fully automatic metadata-to-index pipeline. Reindex affected direct neighbors
as well as the changed entity after content, eligibility or relationship changes.
`reindex-all` cannot discover physically deleted rows; arrange deletion jobs in
the deleting metadata transaction or perform reviewed tracking-record/vector
reconciliation. Final PostgreSQL retrieval checks prevent stale points from becoming
authoritative results, but do not repair the external index.

| Symptom / safe code | Investigation and recovery |
|---|---|
| `semantic_model_mismatch` | Check the single active registry row against the pinned artifact, approved path, provider, dimensions and embedding preprocessing. Correct configuration, run health, then explicitly reindex after a model switch. |
| `semantic_database` / `semantic_transient` | Verify PostgreSQL connectivity, migrations and pool capacity without logging connection credentials. Transient jobs back off; inspect status and worker logs. |
| `semantic_configuration` | Check enablement, validated bounds, local artifact/runtime availability and Qdrant URL. Production cannot use `--fake`; the worker never downloads missing artifacts. |
| Vector timeout/connection/unavailable code | Check the configured Qdrant service and collection with vector CLI `status` and `validate-collection`; transient writes retry. Authentication or incompatible collections require operator correction. |
| `semantic_legacy_vector_scope` | Inspect the historical collection and preprocessing recipe. Repair only verified scope or perform reviewed cleanup; never infer it from the active model. |
| Jobs remain pending | Check API background enablement, hourly idle cadence, prerequisite failures and `available_at` backoff, or inspect external worker supervision when opted out. A one-shot batch may leave additional work pending. |
| Old processing claims | Recovery runs periodically and skips live entity leases. After a crashed process releases its connection, run `recover-abandoned`; recent/live claims are deliberately untouched. |
| `semantic_source_changed` / repeated failures | Source freshness checks reject concurrent edits. Let writes settle, diagnose the safe code, then retry reviewed failures. Attempts are finite. |
| Old or missing search matches | Check trigger coverage, lifecycle/publication eligibility and index-record state. Reindex affected entities/neighbors. Unchanged indexed hashes skip inference; missing externally removed points require reviewed reconciliation rather than assuming a normal reindex forces every write. |

Run sequentially against an isolated migrated PostgreSQL 16+ database (never production):

```bash
DB_NAME=marketplace_test uv run --no-sync alembic upgrade head
DB_NAME=marketplace_test EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false \
uv run --no-sync pytest tests/semantic_index/indexing/test_semantic_worker.py tests/semantic_index/indexing/test_semantic_worker_mysql.py \
tests/migrations/test_semantic_index_migration_mysql.py tests/semantic_index/test_semantic_index_mysql.py -q
```

The PostgreSQL worker suite exercises CLI fake health/one-shot processing and all three
entity types without real inference or an external vector service.

## Model-agnostic embedding service

`app/semantic_index/embedding/` supplies the async `EmbeddingService` protocol:

```python
from app.semantic_index.embedding.contracts import EmbeddingService


async def example(service: EmbeddingService) -> None:
    documents = await service.embed_documents(
        ("Customer policy renewal history.", "Klantverloop en klantbehoud.")
    )
    query = await service.embed_query("Find customer churn data")
    info = await service.get_info()
    ready = await service.is_ready()
```

Results are frozen typed models with tuple vectors, dimension, actual embedded
token count, truncation/normalization flags, model ID/revision, backend ID and
preprocessing version. Batch results preserve order and duplicates and contain
no partial success. No tensors, source text, device handles or filesystem paths
are returned. This is an internal application service, not a public HTTP API.
Future authorization-aware callers supply their own text; the service does not
load entities, build semantic representations or persist embeddings.

### Composition and ownership

The existing FastAPI lifespan creates exactly one service for its model manager
at `app.state.embedding_service`, without loading weights. Future HTTP consumers
can use `EmbeddingServiceDependency` from `embedding/factory.py`. Other consumers
call `create_embedding_service(settings, model_manager)` explicitly; tests can
inject an `EmbeddingBackend` through its `backend=` argument.

The manager owns acquisition/loading/unloading; the backend only uses its leased
loaded runtime. The service owns validation, batching, capacity, result contracts
and safe errors. The concrete Qwen backend owns instructions, tokenization,
pooling and conversion. Lower-level backend operations are synchronous by design:
the service runs the **whole request** in the existing AnyIO worker pool. A
backend exposes lightweight capabilities and a synchronous request-session
context manager with separate document/query encoding methods. Future backends
implement these model-agnostic contracts and declare a vector-recipe identifier,
without changing the public service interface.

One manager lifecycle mutex leases a single loaded revision across all internal
batches. It intentionally serializes model inference, including requests through
different services sharing that manager, rather than introducing a read/write
lock. Load, inspection, unload and reload wait for the whole inference request.
Concurrent first use loads only one model copy. The download file lock is never
held during inference. This conservative design favors lifecycle safety over
parallel execution on a single CPU model.

Readiness and information calls are lightweight: they do not load weights,
download artifacts or run inference. `is_ready()` is false until an explicit
embedding operation or eager model startup loads the compatible model.
Information may have a null revision before a pinned model is configured;
successful embeddings always require a revision. Changing the manager's identity
requires a new composed service; the existing service rejects identity changes.

### Verified Qwen vector recipe

The [pinned official model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/blob/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/README.md)
uses `AutoModel`, left padding, attention masks, last-token pooling and L2
normalization. The artifact's configuration has a 1024-wide hidden state and a
32768-token model context. Its tokenizer has a larger generic limit, which is
**not** used as the service/model limit. Its existing padding token is required;
we do not invent a replacement.

Documents receive no instruction. Queries receive exactly this format, matching
the card's Transformers example (no added space after `Query:`):

```text
Instruct: Retrieve relevant enterprise data products, business terms, and use cases that support the user's business information need.
Query:Find data for insurance customer churn prediction
```

The instruction and its version are deployment configuration, never request
options. Text preprocessing converts CRLF/CR to LF and isolated Unicode
surrogates to U+FFFD. It preserves other Unicode, case, punctuation, whitespace
and leading/trailing content. There is no lowercasing, translation, stemming,
HTML stripping, deduplication or entity-specific formatting.

Tokenization counts the complete formatted input, then preserves its leading
tokens up to the resolved limit. Counts in results reflect **embedded** tokens
excluding padding, including the query instruction. Inputs exactly at the limit
are not marked truncated. `truncation=False` rejects over-limit inputs with a safe
item index, instead of chunking or silently dropping content. Very small query
limits can consume their entire budget in the instruction prefix; callers should
use the default unless deliberately configuring another versioned recipe.

Pooling selects the final nonzero attention-mask position separately for each
row, supporting either left- or right-padded mixed-length tensors. All-padding
or malformed masks fail explicitly. Inference disables gradients and KV caching.
The backend converts only pooled vectors to independent CPU floats; it retains
no request tensors. L2 normalization rejects NaN, infinity and zero magnitude,
using `math.hypot` to avoid ordinary sum-of-squares overflow/underflow.
The service independently checks dimensions, finiteness and unit norm with
absolute/relative tolerance `1e-5`; malformed outputs are never repaired.
Only full 1024-dimensional Qwen output is supported in this phase. Reduced
dimensions are rejected; no unverified Matryoshka path is exposed.

### Configuration, limits and compatibility

All `EMBEDDING_SERVICE_*` settings appear in `.env.example`. Defaults:

| Setting suffix | Default | Meaning |
| --- | --- | --- |
| `BACKEND` | `qwen3_local` | `qwen3_local` or `azure_openai`. The hosted backend reads `EMBEDDING_AZURE_ENDPOINT`, `_API_KEY`, `_API_VERSION` (falling back to `AZURE_OPENAI_*`), `_DEPLOYMENT` (default `text-embedding-3-small`), `_MODEL_VERSION` (bump when the deployment is re-pointed; it changes the vector collection), `_DIMENSIONS` (default 1536), `_TIMEOUT_SECONDS` and `_MAX_RETRIES`. Token limits are estimated from character counts. Admin start/status and the provisioning script remain Qwen-specific. |
| `BATCH_SIZE` | 8 | Texts per internal inference batch |
| `MAX_BATCH_SIZE` | 32 | Hard document request limit (maximum 32) |
| `MAX_INPUT_TOKENS` | 2048 | Service token ceiling, no larger than manager ceiling |
| `MAX_INPUT_CHARACTERS` | 50000 | Per-text input limit before tokenization |
| `MAX_CONCURRENT_REQUESTS` | 2 | Admitted requests, including lifecycle-lock wait |
| `QUEUE_TIMEOUT_SECONDS` | 30 | Maximum capacity wait, not an inference timeout |
| `NORMALIZE` | true | Mandatory for Marketplace vectors |
| `PREPROCESSING_VERSION` | v1 | Operator-managed vector recipe version |
| `QUERY_INSTRUCTION_VERSION` | v1 | Instruction version |

`EmbeddingRequestOptions` permits only full dimensions, a positive token ceiling
no greater than the configured ceiling, mandatory normalization and a truncation
flag. Capacity uses a per-service limiter, with a bounded wait and typed timeout.
The asyncio-based application drains cancelled worker requests before releasing
capacity, including direct task cancellation, so cancelled inference cannot
silently increase model pressure. No new executor or opaque retry is created.

Vector-affecting changes require a preprocessing-version bump and future
reindexing: instruction/format, tokenizer or model revision, text normalization,
token ceiling, truncation, pooling, dimensions, normalization or runtime numerical
behavior. To prevent accidental version aliasing, result preprocessing versions
append a deterministic 16-hex recipe fingerprint to the configured label, for
example `v1:<fingerprint>`. This includes the backend recipe, instruction and
version, text policy and resolved request options. Thus token-limit overrides
also produce distinct result versions. Model identity/revision remain separate
metadata; batch size/capacity are operational settings, not semantic recipes.
The fingerprint complements, rather than replaces, deliberate version review.

`EmbeddingServiceError` carries an `EmbeddingErrorCode` and optional global input
index. Codes distinguish configuration, input, batch/length, options/dimension,
model-not-ready, backend, output, normalization and capacity errors. Public
messages contain no text, token IDs, tensor contents, paths or credentials.
Runtime causes are chained for internal debugging only; never serialize chained
exceptions into API responses. Logs include safe operation/model identity, batch
counts, tokens, truncation, dimensions, elapsed time and queue wait, never vectors
or source text. No metrics platform is added.

### Tests and explicit diagnostics

Normal tests use a fake backend and deterministic small tensor/tokenizer fixtures,
never real weights or downloads. The model-runtime extra is needed for the Qwen
tensor tests; without it those tests skip. Reuse the backend-contract assertions
in `tests/semantic_index/embedding/test_embedding_service.py` for future adapters, and extend the factory
at its single selection point.

```bash
EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false uv run --no-sync pytest \
  tests/semantic_index/embedding/test_embedding_service.py tests/semantic_index/embedding/test_embedding_qwen.py \
  tests/semantic_index/model_runtime/test_embedding_model_runtime.py -q
```

The following explicitly opt-in commands require an already validated **local**
model, load one copy, run no download and release it afterward:

```bash
EMBEDDING_SERVICE_REAL_TEST=1 uv run --no-sync pytest \
  tests/semantic_index/embedding/test_embedding_service.py::test_real_local_embedding_service -q
uv run --no-sync python -m app.semantic_index.embedding.smoke --run
```

The real-model correctness test checks English and Dutch document/query paths,
1024 dimensions, finiteness, unit norms and repeatability (`1e-5` absolute and
relative tolerance). The separately executed semantic smoke diagnostic compares
relevant and unrelated candidates for English and Dutch churn queries, reporting
only similarities. It detects catastrophic setup mistakes, not general semantic
quality; Recall@10/nDCG@10 evaluation remains a later retrieval phase.

The worker and vector-store sections above cover representation construction,
hashing and persistence. Hybrid retrieval is documented above. Reranking,
semantic MCP tools and frontend work remain deferred.

## Marketplace MCP discovery

The API mounts a FastMCP Streamable HTTP endpoint at `/mcp` by default. It adds
authenticated read tools plus one governed access-request tool without converting or replacing
the REST API:

- `get_access_request_status` (only the authenticated caller’s own submitted requests and approvals; independent agents see their own agent-attributed requests)
- `find_governance_gaps` (bounded global metadata omissions)
- `search_marketplace` (global discovery across seven metadata types)
- `get_business_term`, `get_use_case`, `get_asset`, `get_source_system` (global metadata details by ID)
- `search_data_products`
- `get_data_product`
- `search_use_cases`
- `search_business_terms`
- `get_related_entities`
- `get_glossary_context`
- `get_lineage` (recorded table/column dependencies; same limits and directions as the lineage API)
- `search_source_systems` (system name and/or Application owner full name/username; includes safe catalogue metadata and pagination)
- `search_assets` (asset name, source system name/ID or directly linked Data Product name/ID; includes definitions, ownership and supported lineage levels)
- `request_data_product_access` (prepare a saved review, then submit after explicit confirmation using its stable UUID request key)
- `get_cdes_without_quality_checks` (bounded coverage findings; traces through published Business Term–Data Product and direct Product–Asset links)
- `get_data_products_without_quality_coverage` (Products whose Assets have no active checks; separately counts Products without Assets and checks without usable results)
- `get_data_products_with_low_quality` (current adverse Product assessments using the existing scoring/RAG policy; Unknown assessments are excluded)
- `get_source_systems_without_quality_checks` (Source Systems with no or partial active check coverage across active Assets)
- `get_use_cases_at_quality_risk` (potential risk only through explicit Use Case–Data Product associations; not proof of business impact)

The five Data Quality insight tools are read-only and bounded (25 findings by
default, up to 50 per page). They use the existing Data Management Maturity
authorization and resolved Data Domain scope. Independent agents need the
individual tool grant plus the maturity read and enterprise-read permissions;
these tools are not global-read grants. Source System Data Domain filters can
include enterprise-shared Sources, and Application Domain selection includes
descendants. Product quality is reused from the current Data Quality assessment
service without recalculating or persisting assessments.

These findings describe current catalogue relationships and current assessments,
not historical trends. A Critical Data Element is traced only through published
Business Term–Data Product links and direct Product–Asset associations; absent
relationships are reported as unresolved mappings, not as measured poor quality.
Use Case findings require an explicit Use Case–Product link and describe potential
risk only. Missing checks, checks without usable results, unknown assessments,
and measured adverse quality remain distinct states.

Persisted per-Asset quality snapshots retain whole-second UTC observation
timestamps without rounding into the future; PostgreSQL columns also support
microseconds. Freshness is still
evaluated at the actual assessment time; a new snapshot is immediately eligible
for historical trend queries.

Run the server and apply database migrations as described above:

```bash
uv run --no-sync uvicorn app.main:app --reload --no-access-log --host 127.0.0.1 --port 8000
```

Connect an MCP client to `http://127.0.0.1:8000/mcp`. The client must send the
existing `marketplace_session` cookie from an authenticated Marketplace login.
The MCP tools read identity only from this signed cookie; they do not accept
user IDs, roles or other identity claims as tool arguments. Do not expose the
local endpoint outside a trusted environment or put real session cookies in
client configuration or source control.

For a local MCP Inspector/client, configure the endpoint as Streamable HTTP and
provide the cookie through that client's protected local header configuration:

```json
{
  "mcpServers": {
    "marketplace": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Cookie": "marketplace_session=<local-session-cookie>"
      }
    }
  }
}
```

Example calls use a JSON object under the tool's `input` parameter:

```json
{
  "tool": "search_data_products",
  "arguments": {
    "input": {
      "query": "customer retention",
      "domain_ids": [4],
      "limit": 10
    }
  }
}
```

```json
{
  "tool": "get_data_product",
  "arguments": {
    "input": {
      "data_product_id": 12,
      "include_relationships": true,
      "relationship_limit": 50
    }
  }
}
```

```json
{
  "tool": "search_use_cases",
  "arguments": {
    "input": {
      "query": "customer retention",
      "statuses": ["active"],
      "limit": 10
    }
  }
}
```

```json
{
  "tool": "search_business_terms",
  "arguments": {
    "input": {
      "query": "customer",
      "include_synonyms": true,
      "limit": 10
    }
  }
}
```

```json
{
  "tool": "get_related_entities",
  "arguments": {
    "input": {
      "entity_type": "data_product",
      "entity_id": 12,
      "direction": "both",
      "max_depth": 2,
      "max_entities": 50,
      "max_relationships": 100
    }
  }
}
```

```json
{
  "tool": "get_glossary_context",
  "arguments": {
    "input": {
      "query": "customer",
      "include_related_terms": true,
      "include_linked_entities": true,
      "limit": 10
    }
  }
}
```

Configure `MCP_PATH` to change the mount path and `MARKETPLACE_BASE_URL` when
the Vue application is hosted at a non-root base URL. Retrieval defaults and
hard maxima are centralized in `MCP_*` settings: search returns at most 50
results, query text is at most 255 characters, and relationship traversal is
limited to depth 3, 100 total entities, and 200 relationships. Relationship
filters are constrained to represented relationship keys; the graph reports
truncation when its entity or edge budget is reached.

Discovery delegates matching to the existing Marketplace search service and
uses feature services for entity reads and visibility. The shared search
supports product and use-case metadata plus term names, definitions, glossary
names, and explicitly named synonym/abbreviation properties. It does not
perform semantic/vector search or search tags, which are not modeled as
searchable fields. Data-product and use-case ownership summaries contain names
only; email addresses are not returned. Relationship traversal is limited to
data-product/use-case/term/glossary/asset associations and typed term or Asset
relationships represented in the current schema.

Run the server tests and checks with the standard backend commands:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

Connector test modules skip explicitly when their required Python driver is not
installed (`duckdb`, `pymongo` including BSON support, `oracledb`, `psycopg`, or
`pyodbc`), rather than blocking collection of the rest of the suite. Shared native
lineage tests still run without those drivers; only their adapter-specific tests
skip. Tests that use the default connector registry require all of its drivers,
including when registry lookup happens inside schema validation or connection
management. Other tests in those modules remain enabled.
Run `uv run --no-sync pytest -rs` to see the
missing-driver reasons. Existing live-source opt-ins and isolated PostgreSQL `_test`
database requirements still apply when drivers are available. These test skips do
not make the drivers optional for the application; restore the declared
dependencies with `uv sync --locked` before using the affected connectors.

Future discovery tools should remain thin adapters over existing feature
services. Add a shared service only for a genuinely new Marketplace capability,
and preserve cookie-derived identity, record-level visibility, bounded
retrieval, structured Pydantic responses, and read-only behavior.

## Domain organization and DDD fit

The backend is organized by business capability. API feature packages group
their relevant routes, schemas, persistence models and services. The main
boundaries are Domains and Glossaries; Business Terms and their revision
lifecycle; Relationships and their glossary-scoped types; Data Products; Data
Use Contracts; Use Cases; and technical Assets and Source Systems. Users,
Activity, Search and Taxonomy provide supporting capabilities. Connectors
isolate technical-metadata discovery from persistence.

This is a domain-oriented, feature-sliced architecture that follows the
organizational parts of Domain-Driven Design: related behavior is grouped by
capability, and selected boundaries such as term revision and relationship
publication have explicit lifecycle rules. It is not strict tactical DDD:
several services use SQLAlchemy models and sessions directly, some shared
helpers translate persistence failures into HTTP errors, and cross-feature
workflows coordinate through feature services. The current code therefore has
some coupling between application, persistence and transport concerns.

Keep changes incremental: route handlers should remain HTTP adapters; feature
services should own authorization and business workflows; repositories should
be used where query or persistence logic benefits from a clear owner; and shared
infrastructure should stay independent of feature rules. Do not add a repository,
aggregate or extra layer to every package by default. Extract or decouple a
boundary when a feature change needs it, and preserve the established synchronous
session and transaction behavior.

`DELETE /domains/{domain_id}` is available to the domain's functional owner or
an admin. It atomically deletes the domain and all descendant domains, including
their glossaries, business terms and revision history, relationship types,
data products, use cases, stewardship assignments, taxonomy mappings and activity
records. Users are retained and their responsibilities for deleted domains are
removed.
Technical Assets and records belonging to other domains are retained; associations
to removed products/terms and external parent-glossary references are cleared.
This explicit cleanup uses the existing foreign keys; no schema migration is
required. Ordinary term/revision and relationship-type lifecycle rules are unchanged.

Technical Asset Data ownership is optional. `POST /assets` and
`PATCH /assets/{id}` accept `data_owner_id` referencing an existing User;
explicit `null` clears the assignment, whereas omission preserves it.
Only existing Asset managers (admins and stewards) can change ownership.
The API manages `data_owner_since`, preserving it when the same owner is selected.
`GET /assets/{id}` includes `ownership.effective` (owner first/last name, assignment
date and originating Asset) or `ownership.conflicts` for different owners at the
same nearest ancestor depth. Inheritance follows only incoming `contains` edges,
at any depth, with cycle detection and without updating descendants. An explicit
assignment overrides inheritance, and clearing it re-evaluates current ancestors.
Source synchronization preserves these curated assignments. Users with direct
assignments must be unassigned or replaced before deletion. The PostgreSQL
baseline includes these ownership fields.

### Technical Asset lineage

`GET /assets/{asset_id}/lineage` returns an authenticated, graph-oriented view
of persisted technical lineage. `direction` is `upstream`, `downstream`, or
`both` (default); `depth` is the number of lineage hops from the root/frontier
(default 2, range 1–5); and `level` is `table` or `column` (default `table`).
The response includes the root Asset, typed nodes, persisted edges, hierarchy
context, node distances/directions, and `truncated` when a graph safety limit
prevents a complete result.

`contains` describes structural hierarchy and supplies catalog/schema/table
context; it is never lineage. `data_flow` describes lineage, with each persisted
edge oriented `source -> target` (`upstream -> downstream`). Table-level reads
return only explicit table-to-table edges, for example
`raw.customer -> curated.dim_customer`. Column-level reads return only explicit
column-to-column edges, for example
`raw.customer.first_name -> curated.dim_customer.full_name`. A table may be the
root of a column-level request; its direct columns form the distance-zero
frontier. Table-level edges, matching names, and containment never imply column
mappings.

Verification:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pyright
```

Ruff configuration in `pyproject.toml` enables Python error checks, unused
imports/variables, import ordering, modern Python 3.12 syntax, and Bugbear checks.
FastAPI's immutable dependency/parameter declarations are recognized without
disabling mutable-default checks. Run `uv run ruff check . --fix` for safe fixes
and `uv run ruff format .` to format Python code.

Pyright uses basic type checking and the uv-managed `.venv`, covering `app/`,
`migrations/`, `scripts/`, and `tests/`. Install the development
dependency group with `uv sync` before running these checks.
Tests narrow optional database results and inspect concrete SQLAlchemy column
types before using type-specific attributes. Use `model_validate` for raw
Pydantic input payloads (including coercion and rejection cases); use typed
constructors for already-normalized values. Keep these checks enabled for tests
as well as application code.

If registry access is unavailable but the project environment is already
installed, `uv run --no-sync ...` runs the same checks without resolving packages.
PostgreSQL integration tests require a dedicated database whose name ends in
`_test`, such as `marketplace_test`. Fixtures create, migrate and drop their own
unique schemas within it. The role needs schema creation privileges, not
`CREATEDB`. Never point resetting tests or migration verification at the
development application database or production, and run shared-database suites
sequentially.

Use a dedicated test account with a nonempty `DB_PASSWORD`. Real discovery and
scan tests reuse the configured credentials as source credentials; blank passwords
are deliberately rejected. The database must support ICU and the trusted
`unaccent` extension. Preserve fixture ownership checks; do not grant global
privileges or reuse another process's schemas. External MySQL connector tests
remain provider-specific and require their own explicit live-source setup.

Seed-bootstrap fixture schema creation and cleanup use operator connections, not
the bounded application engine: dropping a populated test schema can legitimately
take longer than a request's SQL timeout. Application timeout protections remain
unchanged.

#### Gated migration and seeded-catalogue tests

The normal seed/migration selection includes explicitly gated tests. Run these
separately and sequentially; do not remove their safety guards to increase test
coverage:

| Tests | Required disposable configuration |
| --- | --- |
| Domain architecture acceptance | `RUN_DEMO_ARCHITECTURE_TESTS=1`, `DB_NAME=marketplace_test`, and the complete demo catalogue. Run `tests/scripts/test_demo_domain_architecture_mysql.py`; negative scenarios roll back without resetting the catalogue. See [coverage and repeat-seed validation](../docs/demo-vertical-linkage-seeds.md). |
| ODCS seed integration | `RUN_ODCS_SEED_INTEGRATION=1`, `DB_NAME=marketplace_test`, and the complete demo catalogue. Do not mix this populated schema with database-resetting suites. |

Historical revision/backfill probes have been replaced by consolidated baseline
coverage. Fresh-install, ORM-alignment, reference-data and database-protection
checks use fixture-owned isolated PostgreSQL catalogues. Baseline downgrades refuse
business data before removing any protections. See the
[baseline workflow and structural comparison](migrations/README.md) for comparing
two existing schemas without reading or changing application data.

Keep test credentials in a protected local environment outside version control
and export them before running Alembic or pytest. Apply `uv run alembic upgrade
head` before `uv run pytest`, run database suites sequentially, and keep the
migration files unchanged until validation finishes. Use a separate disposable
PostgreSQL 16+ instance or a fresh dedicated `_test` catalogue when other work is using
the existing test database.

Dependencies default to public PyPI. Configure approved proxy, certificate trust and registry credentials in the operator environment. If you have already provisioned a compatible virtual environment, use `uv run --no-sync` to reuse it. [Server setup](../docs/installation.md#server-setup)

Copy `.env.example` to `.env` and set the database credentials and `ENCRYPTION_KEY`.
After installing dependencies, explicitly generate a Fernet key with
`uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`
and store it in protected deployment configuration. It must be a URL-safe
base64-encoded 32-byte key. This replaces `SESSION_SECRET` for both session-cookie
and taxonomy-preview HMAC signing, and also enables authenticated credential
encryption. Old signing values are not accepted as a fallback. A changed key
invalidates sessions/preview tokens; encrypted credentials require the original
key until they have been deliberately re-encrypted. Keep a protected backup.

The shared `/users` directory, `/users/search`, user profiles, and owned-entity
lists require authentication and remain available to guests and admins for owner
metadata and selection. User creation requires an admin. `/admin/users` is
restricted to admins and supplies the Manage users page. User updates and deletion
enforce their own authorization checks. Keep the API local-only and do not expose
it to an untrusted network.

## Data Use Contract persistence

The PostgreSQL baseline creates `data_use_contract` and
`data_use_contract_data_product`. Apply the complete baseline with
`uv run alembic upgrade head`; there is no feature-specific downgrade.
The baseline refuses downgrades that would remove populated application tables.
Both models are registered in the shared metadata and inherit maintained timestamps.
The contract has a required Use Case and requester, purpose, justification, start
date and status (default `proposed`); an optional end date cannot precede its start.
Each unique contract/product pair stores its responsible owner, approval status
(default `pending`), optional comment and decision timestamp. Foreign keys to Use
Cases, products and users restrict deletion while referenced; deleting a contract
cascades to its approval records. Existing deletion workflows do not remove
contracts implicitly.

DUC request and response contracts are defined in
`app/data_use_contracts/schemas.py`.
`DataUseContractCreate` requires a positive `use_case_id`, a non-empty list of
positive, unique `data_product_ids`, non-blank purpose and justification, and a
start date. The optional end date cannot precede the start date. Surrounding
whitespace is stripped from purpose and justification.
`DataUseContractUpdate` replaces purpose, justification and dates only; omitting
the end date clears it. Use Case and included Data Products are fixed on update.
Both requests forbid extra fields, including status, requester and approval data.
Positive IDs validate input shape only; the creation service also checks that
the Use Case and every requested product exist.

`DataUseContractResponse` includes the Use Case, requester, included Data
Products, responsible owners, independent approval decisions and all contract
and approval timestamps. Nested entity responses reuse existing public schemas
and exclude passwords. `DataUseContractApprovalResponse` represents the persisted
approval state, including `pending`. The separate
`DataUseContractApprovalRequest` requires `approved` or `rejected`; rejection
requires a non-blank comment, while approval comments are optional. Owner
identity and decision timestamps are server-managed.

`GET /data-use-contracts/{id}` uses `DataUseContractDetailResponse`, extending
the full response with a required domain (ID/name) on each approval association
and an `approval_summary` (total/pending/approved/rejected). Counts are derived
from the actual associations at read time; nothing is persisted or transitioned.
Responsible owners remain the association's stored owner snapshot, not the
product's current owner. The canonical read takes three SELECTs independent of
product count: contract/Use Case/requester, product approvals/products/owners,
and one bulk domain lookup. It preserves the existing requester/assigned-owner/
admin visibility checks. Create, update and decision response shapes are unchanged.
No schema migration is required for this read enrichment.

`app/data_use_contracts/service.py` owns atomic creation and approval decisions.
`create_data_use_contract` validates existing endpoints, non-empty unique product
IDs, and snapshots each current `DataProduct.data_product_owner_id` while holding
shared product locks. One commit persists the proposed contract and all pending
approvals; a database failure rolls back the entire operation.
`approve_data_product` and `reject_data_product` address one product within a
contract. Only the snapshotted responsible owner may decide a pending approval
for that product before implementation. Completed decisions cannot be revised:
stale/repeated submissions return `409` without changing comments or timestamps.
Requesters, other product owners and
admins have no approval rights unless they are that record's responsible owner.
Unauthorized decisions return `403`; implemented contracts remain restricted.
Rejections require a non-blank comment; approvals
replace comments only when supplied. Decisions use server-generated UTC timestamps.
The contract row is locked before reading current approvals to serialize concurrent
decisions; approval rows are refreshed with locking reads before aggregation.
Only the selected approval and derived contract status change.
`calculate_contract_status` derives `rejected` if any product is rejected,
`approved` if all are approved, and `proposed` otherwise. An empty approval set is
invalid, not automatically approved. Implemented contracts reject further decisions
with `409`; no operation here sets `implemented`. No event listeners, triggers,
model setters, API routes or frontend flows implement this lifecycle.

### Data Use Contract API

All DUC endpoints require the existing session-cookie authentication.
Every signed-in human user can list, search and read all contracts, regardless
of requester, approval ownership, domain or platform role. Missing contracts
return `404`. Personal request/task filters remain scoped to the authenticated
user, and editing, approval and implementation retain their existing authority
checks. Current product ownership does not transfer historical decision rights.

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/data-use-contracts` | Create atomically; return full contract with `201` |
| GET | `/data-use-contracts` | Return lightweight paginated overview and approval summaries |
| GET | `/data-use-contracts/summary` | Return total and per-status counts within the caller's visibility |
| GET | `/data-use-contracts/pending-reviews/me` | Return paginated pending approval records assigned to the authenticated owner |
| GET | `/data-use-contracts/reviews/me/summary` | Return actionable pending and all-time approved/rejected counts assigned to the authenticated owner |
| GET | `/data-use-contracts/{contract_id}` | Return full contract and approvals |
| PATCH | `/data-use-contracts/{contract_id}` | Replace editable purpose, justification and dates |
| POST | `/data-use-contracts/{contract_id}/data-products/{data_product_id}/approve` | Record owner approval and return full updated contract |
| POST | `/data-use-contracts/{contract_id}/data-products/{data_product_id}/reject` | Record owner rejection and return full updated contract |

The collection now returns `{items, total, page, page_size, total_pages}`.
Items use dedicated overview schemas rather than the full detail response.
Each includes `id`, a presentation-only `reference` (`DUC-{id:04d}`), `purpose`, status,
Use Case identity/name/description, every included product with its domain,
`submitted_by` (ID/display name), UTC `submitted_at` from the creation timestamp,
start/end dates, actual per-approval counts, and pending product/owner reviews.
User display names use first/last names, falling back to the existing username.
Creation, update and decision responses remain unchanged; the detail extension
described above is additive.

Collection filters `status`, `use_case_id`, `domain_id`,
`submitted_by_user_id`, `requested_by_me=true`, `pending_my_approval=true`
and `data_product_id` combine with AND and always respect visibility.
The domain filter matches any included product, not the Use Case domain.
Search matches Use Case/product names with literal substring matching and
also recognizes exact numeric IDs or `DUC-` references (case-insensitive,
zero padding accepted). Product/domain filters select contracts through EXISTS:
contracts count once, and every product is retained in the result.

Pagination uses `page=1`, `page_size=25` (maximum 100); an empty dataset has
`total_pages=0`. Database-side sorting defaults to `sort_by=created_at` and
`sort_direction=desc`. Allowed sort fields are `created_at`, its alias
`submitted_at`, `start_date`, `end_date` and `status`; direction is `asc`/`desc`.
ID descending breaks ties. Status sorting follows the PostgreSQL enum declaration
order (`proposed`, `approved`, `rejected`, `implemented`); null end dates sort
first ascending and last descending.
Legacy `offset`/`limit` remain supported and are documented as deprecated.
They cannot be combined with non-default `page`/`page_size`. With legacy
pagination, offset is applied exactly; returned page is `offset // limit + 1`
(limit defaults to 25 when omitted).

The summary uses a single aggregate SELECT and the same visibility as the
collection/detail endpoints. `requested_by_me=true` scopes it to the authenticated
requester's own contracts, including for admins. Other collection filters do
not narrow the summary.
`/pending-reviews/me` accepts `page`/`page_size` (default 25, maximum 100),
`search` (maximum 255 characters), `domain_id`, `sort_by=submitted_at|start_date`
and `sort_direction=asc|desc`. The default is oldest submitted first, with
association ID ascending as the deterministic tie-break. Search covers literal
Use Case/product/requester names, requester username and exact numeric/DUC IDs.
The domain belongs to the exact task's Data Product, not any other product in
the contract. Identity always comes from authentication, never a caller-selected
owner ID. Counts and pagination operate on approval associations, not contracts.

`DataUseContractPendingReviewPage` retains `{items,total,page,page_size,total_pages}`.
Each `DataUseContractMyPendingReview` adds `approval_id`,
`task_type=data-use-contract-approval`, `approval_status=pending`, product
`icon`/`domain`, `purpose`, `justification` and `days_pending` to the existing
contract reference, Use Case, product, submitter, UTC submission timestamp and
start date. Days pending uses UTC calendar dates and is clamped to zero for future
submission timestamps. It is an age, not an SLA.

The queue and review summary exclude pending associations on implemented contracts.
Other pending associations on rejected contracts remain decidable, preserving the
existing per-product lifecycle; subsequent approvals cannot reopen that contract.
`DataUseContractReviewSummary` returns `{pending,approved,rejected}` from one SQL
aggregate scoped to the stored approval owner. Pending counts actionable rows;
approved/rejected counts are all-time assigned associations, including implemented
contracts. Search/domain filters do not narrow these summary metrics.

Overview loading takes at most three SELECTs (count, contract headers joined
to Use Case/requester, all approval/product/domain/owner rows for the page).
Empty pages take two. Pending-review pages take two SELECTs; summary takes one.
Query counts are independent of page length. Detail reads still take two.
No redundant counters, reference columns, new indexes or migrations are needed;
the existing DUC/approval lookup indexes and product domain index are reused.

### Governed products on Use Case details

`GET /use-cases/{id}` now also returns the existing owner and domain response
models alongside its existing readable `business_terms`. No new persistent
Use Case fields are introduced.

The embedded contracts table reuses `GET /data-use-contracts?use_case_id=<id>`
with a five-item page, newest first. It includes every product on each selected
contract without per-row requests.

`GET /use-cases/{id}/contract-data-products?offset=0&limit=5` returns
`UseCaseContractDataProductPage` (`items`, `total`). Each item extends the
existing Data Product response with `domain`, current `owner` and
`contract_count`. `limit` is bounded to 1–100; offset must be nonnegative.
An unknown Use Case returns `404`, an existing case without readable contracts
returns empty collections, and authentication is required.

The query groups approval associations by product and counts distinct DUC IDs
after selecting contracts for exactly this Use Case with the existing
requester/snapshotted-owner/admin visibility predicate. The direct
`data_product_use_case` discovery table is not queried. Counts include all
readable DUC lifecycle states, do not imply approved access, and exclude
invisible contracts. Product metadata shows the current product owner, not
the historical approval owner. Three SELECTs cover existence, total distinct
products and joined paginated product/domain/owner data, independent of page
length. These reads make no writes and require no new migration.

PATCH follows the existing complete-information update schema: purpose,
justification and start date are required; omitted/null end date clears it.
Only the requester or an admin may edit, and all approvals must still be pending;
editing after a decision or implementation returns `409`. Product membership,
Use Case, requester, status and approval fields cannot be edited. Update and
decision services lock the same contract row to prevent races.

Approval bodies are `{}` or `{"approval_comment": "..."}`. Rejection bodies
require `{"approval_comment": "non-blank reason"}`. Do not send `approval_status`
or decision timestamps: each endpoint determines its decision and the service
generates the timestamp. Only the stored responsible owner can decide, even for
admins; unauthorized decisions return `403`. Missing products/contracts return
`404`, invalid input/references `422`, and persistence conflicts `409`.
No frontend code or handwritten TypeScript API types are introduced.

Focused PostgreSQL verification (isolated test database only; run sequentially):

```bash
DB_NAME=marketplace_test uv run alembic upgrade head
DB_NAME=marketplace_test uv run pytest tests/data_use_contracts/test_data_use_contracts_mysql.py
DB_NAME=marketplace_test uv run pytest tests/data_use_contracts/test_data_use_contract_overview_mysql.py tests/data_use_contracts/test_data_use_contract_api_mysql.py
```

Run database tests only against an isolated PostgreSQL test database; they reset
fixture-owned schema/data. Use [baseline migration tests](migrations/README.md)
for the shipped revision workflow rather than removed feature-specific downgrades.

## Use Case discovery

The PostgreSQL baseline includes the unique Use Case/Business Term
association with foreign keys and non-null, automatically maintained timestamps.
Apply the baseline with `uv run alembic upgrade head` before running the API or seed.
The association means that a Use Case uses a term's business meaning. There is
no compatible Starter Kit type: those types connect Business Terms to other
Business Terms, while generic Asset relationships connect technical Assets only.
No new relationship-type vocabulary or parallel governance Assets are created.

`GET /use-cases/{id}` now also returns `business_terms` with each readable,
non-archived term's `id`, `name`, `glossary_id`, `definition`, and `status`.
Private glossary terms are excluded unless the caller can read that glossary. Personal MCP credentials enforce the same privacy in global search, direct term reads and governance reports; independent-agent global grants remain separately explicit.
This follows existing Business Term visibility, including readable draft terms.
The list endpoint retains its existing response shape and bounded pagination.

Existing `POST /use-cases` and `PUT /use-cases/{id}` accept optional
`business_term_ids` (up to 200 positive, unique IDs). Omit the field on update
to retain links, or supply a list (including `[]`) to replace them explicitly.
Missing, archived or unreadable targets return `422` without partial writes.
Existing Use Case editor permissions apply unchanged; no seed-specific endpoints
or global demo-user privileges are added. Term links are Use Case metadata and
do not publish or modify a term's content/revision lifecycle.

`GET /use-cases` requires authentication and retains bounded pagination
(`offset`, `limit` up to 100). `sort` accepts `name-asc`, `name-desc` and `recent`
(last updated). Search covers name, description, business objective, expected
value, domain name and owner full name/username, treating SQL wildcard characters
as literal text.

Optional repeated query parameters `domain_ids`, `statuses` (`proposed`, `active`,
`retired`) and `types` (`offensive`, `defensive`) combine with AND between
categories and OR within each category. Both `items` and `total` reflect all
applied filters before pagination. Omitting a category leaves it unrestricted.
The schema, permissions and create/update/detail endpoints are unchanged.

Example: `/use-cases?domain_ids=2&domain_ids=3&statuses=active&types=offensive&sort=name-asc&offset=0&limit=12`.

## Auth endpoints

* `POST /auth/register` creates an account from `username`, `firstname`, `lastname`, `email`, `password`, and `password_confirmation`, then logs in. The passwords must match. New local passwords require 12 to 128 characters, including uppercase and lowercase letters, a digit and a symbol (spaces do not count as symbols). Email format is not validated.
* `POST /auth/login` checks `username` and `password` and sets an HttpOnly session cookie.
* `GET /auth/me` returns the logged-in user; `POST /auth/logout` clears the session.

The Vue dev server proxies `/api/*` to this API, so the browser uses the cookie same-origin.

## User endpoints

User responses include `is_disabled`. The PostgreSQL baseline includes this
non-null flag, defaulting to false so new accounts start enabled. Only administrators
may change it, either in `PUT /users/{user_id}` or through
`PATCH /users/{user_id}/status` with `{ "is_disabled": true }` (or `false` to
re-enable). Omitted status preserves access; explicit null is rejected. Disabled
accounts cannot log in or authenticate existing cookies through HTTP, streaming,
or browser-session MCP. Status transitions revoke old cookies permanently, even
after re-enabling. Content, ownership and responsibilities remain attached to the
retained User. Enabled owner searches omit disabled accounts; the directory keeps
them so existing ownership can still be resolved.

Manage users marks disabled rows and shows a Disabled badge. Account settings lets
administrators change status. Deletion uses an HTML warning dialog with Cancel,
Disable user instead, and Delete user permanently. Existing deletion constraints
remain enforced; disabling does not transfer or delete content. An administrator
who disables their own account must be re-enabled by another administrator.
At least one enabled administrator must remain: suspension and role changes
that would remove the last one return `409` with an explanation, without saving
profile or session changes. Disabled administrators do not count as a fallback.
Role changes, suspension and deletion share transaction-held administrator locks
and recheck the acting administrator after waiting, so concurrent requests cannot
remove all administration access. Appoint or enable a replacement first.

* `POST /users` requires an admin and creates a user from `username`, `password`, and `email`; `firstname` and `lastname` default to empty strings when omitted. New users receive the platform role `guest`. Passwords use the same complexity policy as registration; username must be non-empty, and username, email, and names are limited to 255 characters. Invalid input returns `422`; an existing username returns `409` without saving an account.
* `GET /users` is a legacy, bounded array endpoint (`offset=0`, `limit=25`, maximum `100`). `GET /users/{user_id}` returns profile, domain responsibilities and bounded ownership previews.
* `GET /users/identities?ids=1&ids=2` returns only referenced display identities (at most 100 positive IDs per request), including disabled owners. Missing IDs are omitted; domain responsibilities and credentials are excluded. Client overview lookups deduplicate IDs and split larger selections into sequential batches. Regenerate the projection with `npm run generate:user-identities` using the existing OpenAPI generator.
* `GET /users/search?search=...&limit=20&active=true` supplies bounded owner choices. Name, email and username searches reach accounts outside the first result window; unnamed accounts fall back to their username. Owner forms search as users type and retain existing selections independently of current search results.
* `GET /users/{user_id}/owned-entities` returns one user-filtered ownership collection page. `collection` is one of `data-products`, `use-cases`, `data-assets`, `glossaries`, `business-terms`, or `source-systems`; `offset` defaults to `0` and `limit` defaults to `25` (maximum `100`).
* `GET /admin/users` serves the Manage users page and requires the `admin` role. Other authenticated roles receive `403`. It returns `{items, total, catalogue_total, offset, limit}` with stable user-ID ordering; `offset` defaults to 0 and `limit` to 25 (maximum 100). Optional `search` (maximum 255 characters), `role=guest|admin` and positive `domain_id` are applied in PostgreSQL before paging and counting. Domain filters include functional owners and responsibility holders without duplicate users; disabled accounts remain visible. The overview requests 25 rows, debounces search, and reloads after deletion to refill the page. `total` counts matching users; `catalogue_total` counts all directory records. Catalogue displays use targeted identity lookups, and owner pickers use bounded server-side search; no application screen downloads the legacy directory. No database migration is required.
* `PUT /users/{user_id}` updates a user's profile and password. Admins may also change the platform role (`guest` or `admin`) and replace the user's domain responsibilities with a list of `{domain_id, role}` assignments (`steward`, `lead_data_steward`, or `data_domain_owner`). The data-domain-owner responsibility is kept synchronized with `domain.functional_owner_id`.
  Explicit password replacements must meet the new-password policy. Existing passwords continue to work at login, and profile edits with an omitted or null password preserve the current hash. There is no forced expiry or migration of existing credentials.
* `DELETE /users/{user_id}` deletes a user.

Passwords are hashed before storage and are never included in API responses. Interactive API documentation is available at `/docs` while the server is running.

## Domain endpoints

All domain endpoints require a login session cookie.

* `POST /domains` creates a domain and returns `201`.
* `GET /domains?offset=0&limit=100` lists domains ordered by ID. The maximum page size is 1000.
* `GET /admin/domains?offset=0&limit=100` supplies the administrative overview with the same pagination, but requires the `admin` role. Other authenticated roles receive `403`.
* `GET /domains/{domain_id}` reads a domain.
* `PUT /domains/{domain_id}` replaces its name, description, and functional owner.
* `DELETE /domains/{domain_id}` deletes it and returns `204` with no body.

Create and update requests use this shape:

```json
{
	"name": "Customers",
	"description": "Customer data",
	"functional_owner_id": 1
}
```

Responses include those fields plus `id`. The functional owner must be an existing user. Authenticated users can read all domains. Only admins can create domains; functional owners and admins may update or delete a domain, and only admins can transfer functional ownership. Domain responsibility administration is separate from catalog governance: admins, functional owners, and Lead Data Stewards can manage responsibilities.

Missing domains return `404`, denied operations return `403`, invalid input returns `422`, and conflicting writes return `409`. Apply the existing domain migration before using these endpoints; no new schema migration is needed.

`parent_domain_id` may reference an existing domain or be `null` for a root.
Domains have at most three levels: root (1), child (2), and grandchild (3).
Creation and reparenting reject self-parenting, indirect cycles, and any move that
would place a descendant below level 3, returning `422` without saving changes.
Omitting the parent on update preserves it; explicitly setting it to `null`
makes the domain a root. Hierarchy edits and cascading deletion use the same
ordered row locks, and edits inspect current committed parents before validation.

## Effective authorization capabilities

All capability endpoints require a login session cookie. They expose the
server-computed policy results used by the client to show governance actions;
they do not grant access or replace authorization checks on mutation endpoints.

* `GET /authorization/capabilities?resource_type=glossary&resource_id=20`
  returns the effective capability booleans for one resource. Context may be
  supplied using `resource_id`, `domain_id`, `glossary_id`, or
  `data_product_id`, depending on the resource type.
* `GET /authorization/capabilities/batch?resource_type=data_product&resource_ids=10&resource_ids=11`
  returns capability items for 1–100 resource IDs per request.

Supported resource types are `domain`, `glossary`, `business_term`,
`data_product`, `use_case`, `data_use_contract`, `technical_metadata`,
`source_system`, and `platform_administration`. Missing or unreadable private
resources return `404`; invalid identifiers return `422`.

## Glossary endpoints

All glossary endpoints require a login session cookie.

* `POST /glossaries` creates a glossary and returns `201`.
* `GET /glossaries?offset=0&limit=100` lists glossaries ordered by ID. The maximum page size is 1000; add `domain_id`, `parent_id`, or `roots_only=true` to filter. Private glossaries are listed only for their owner, exact-domain Stewards, Lead Data Stewards, Data Domain Owners and admins.
* `GET /glossaries/{glossary_id}` reads one glossary; any existing glossary is readable by signed-in people; missing IDs return `404`.
* `GET /glossaries/{glossary_id}/children` lists readable child glossaries by name.
* `GET /glossaries/{glossary_id}/ancestors` returns root-first breadcrumbs (`items`) and `truncated` when a depth or cycle bound stops traversal; unreadable ancestors are omitted and truncate the chain.
* `GET /glossaries/{glossary_id}/terms?owner_id=&status=draft|published&offset=0&limit=25` pages the glossary's terms (`items`, `total`, `offset`, `limit`; max limit 200).
* `PUT /glossaries/{glossary_id}` replaces its name, description, domain, and glossary owner.
* `DELETE /glossaries/{glossary_id}` deletes it and returns `204` with no body; it returns `409` while the glossary has child glossaries or business terms.

Create and update requests use this shape:

```json
{
	"name": "Customer glossary",
	"description": "Customer vocabulary",
	"domain_id": 10,
	"glossary_owner_id": 1
}
```

Responses include those fields plus `id`. The domain and glossary owner must exist. Private glossaries and all their Business Terms are visible only to the Glossary Owner, administrators, or users assigned Steward, Lead Data Steward or Data Domain Owner in the glossary's exact domain. Responsibility in another or parent domain and Business Term ownership alone grant no private-glossary read access. Catalog mutations require an active Steward, Lead Data Steward, or Data Domain Owner responsibility in the exact domain, or admin authority. Glossary ownership alone does not grant management rights; admins may assign or transfer ownership.

Catalog mutations, including create/update/delete and relationship management,
require an active Steward, Lead Data Steward, or Data Domain Owner responsibility
in the exact domain. Glossary ownership is metadata and does not grant authority.
When moving a glossary, the caller must be authorized in both its current and
destination domains. Glossary parentage does not inherit permissions.

Missing glossaries return `404`, denied operations return `403`, invalid input returns `422`, and conflicting writes return `409`. Apply the current PostgreSQL baseline before using these endpoints.

## Data product endpoints

All data product endpoints require a login session cookie.

* `GET /data-products?offset=0&limit=100` lists data products; `GET /data-products/{product_id}` reads one.
* `POST /data-products` creates a product; `PUT /data-products/{product_id}` updates it. An active responsibility in the exact domain is required; ownership alone does not grant authority. Moving a product requires authority in both domains.
* `DELETE /data-products/{product_id}` is restricted to admins, including when the caller owns the product. Successful deletion returns `204` with no body; non-admins receive `403`, missing products return `404`, and dependent-record conflicts return `409`.

Certification changes and deletion are admin-only. The data products overview
uses effective capability responses for create, edit, and delete actions.

Create/update requests accept `status`: `ideation`, `design`, `build`, `published`,
`contained`, or `retired`. All list, detail, create and update responses include
this field. New products default to `ideation` when omitted. Full updates require
an explicit status; omitted, null or unknown values return `422`.
Status is separate from certification and does not alter existing
visibility, ownership permissions or access controls; no transition restrictions
are imposed.

The PostgreSQL baseline includes the status column with `ideation` as its
new-product default. Apply it with `uv run alembic upgrade head` before running
the API. Removed feature-era status migrations and their downgrade commands
are not part of this installation workflow. Run migration/reset tests only
against an isolated PostgreSQL database, as described in the [baseline guide](migrations/README.md).

### Business context

The Business context tab uses these authenticated APIs:

* `GET /business-terms?archived=false&offset=0&limit=100` and
  `GET /glossaries?offset=0&limit=100` populate the term finder.
* `GET /data-products/{product_id}/business-terms?include_retired=true` lists
  visible term links, including retired links for term managers.
* `POST /data-products/{product_id}/business-terms` proposes a link with
  `{"business_term_id": 11}`.
* `DELETE /data-products/{product_id}/business-terms/{term_id}` unlinks a term;
  `POST /data-products/{product_id}/business-terms/{term_id}/restore` cancels
  a pending unlink. Both require the link's `row_version` in `If-Match`.

Link changes require an active responsibility in the Business Term's exact
domain (or admin authority) and follow the term's working-revision publication
and discard lifecycle.

Apply the current baseline with `uv run alembic upgrade head`
before using this tab. If the finder displays "Something went wrong" and the
API log reports PostgreSQL SQLSTATE `42P01` for `data_product_business_term`, check
`uv run alembic current` against `uv run alembic heads`.
Apply pending migrations, then retry the tab; do not create
the table manually or reset the database.

### Supporting Use Cases

The PostgreSQL baseline includes the unique many-to-many association,
with indexed foreign keys and non-null automatic timestamps. Deleting either
endpoint cascades only its association rows.

* `GET /data-products/{product_id}/use-cases` lists related Use Cases for
  authenticated users, including proposed and retired cases.
* `POST /data-products/{product_id}/use-cases` accepts `{"use_case_id": 11}`.
  A caller with an active responsibility in the product's exact domain (or an
  admin) may link an existing case; it returns the Use Case
  with `201` for a new link or `200` for an existing link.
* `DELETE /data-products/{product_id}/use-cases/{use_case_id}` removes a link
  (`204`); the same product-management permissions apply.

Missing endpoints or links return `404`, denied management returns `403`,
invalid IDs return `422`, and conflicting writes return `409`. Existing product
list/detail and create/update payloads remain unchanged.

## Business Term endpoints

All Business Term endpoints require a login session cookie.

* `POST /business-terms` creates a business term and returns `201`.
* `GET /business-terms?glossary_id=20&offset=0&limit=100` lists terms ordered by ID. `glossary_id` is optional; the maximum page size is 1000.
* `GET /business-terms/{term_id}` reads one business term.
* There is no direct `PUT` or `DELETE /business-terms/{term_id}` route. Use the working-revision, publication and archive operations below.
* `GET /business-terms/{id}/published` and `GET .../working` (manager only) read the published revision and the working draft with properties. `PUT .../working` saves the draft; `POST .../working/publish` publishes the exact revision named in the body; `DELETE .../working` discards it.
* `POST .../archive` and `POST .../restore` toggle `archived`. `GET .../revisions` and `GET .../revisions/{revision_id}` expose history (readers see published revisions only).

### Revision model

A term id is a stable identity owned by one glossary; same names in different glossaries are independent. Content (name, definition, custom name/value `properties`) lives in immutable `business_term_revision` rows with a per-term `revision_number` and `parent_revision_id` lineage, so history survives renaming. `published_revision_id` and `working_revision_id` on `business_term` are the single definition of "current". The `name`, `definition`, `status`, `version` and `current` columns are a server-maintained projection of the published revision (else the working draft); `version` is that revision's number, `current` means a pointer exists, and `archived` is authoritative. Revision creation and publication are transactional.

Concurrency: responses carry `ETag: "<row_version>"`. Every revision/archive mutation requires `If-Match` (`428` if missing, `412` if stale). Editing and relationship management require an active responsibility in the exact domain. Publication, archive, and restore are limited to admins, Lead Data Stewards, and Data Domain Owners; term ownership alone grants no authority.

Limitations: no approval engine; no immutable audit table (`marketplace_activity` is telemetry); drafts of never-published terms remain readable by authenticated users; no per-glossary contributor grants; no name uniqueness within a glossary. The PostgreSQL baseline includes the Business Term revision schema; importing legacy terms requires a separately validated reconciliation of revision pointers.

Create and update requests use this shape:

```json
{
	"name": "Customers",
	"description": "Customer data",
	"functional_owner_id": 1
}
```

Responses include those fields plus `id`. The functional owner must be an existing user. Authenticated users can read all domains. Only admins can create domains; functional owners and admins may update or delete domains, and only admins can transfer functional ownership.

Missing domains return `404`, denied operations return `403`, invalid input returns `422`, and conflicting writes return `409`. Apply the existing domain migration before using these endpoints; no new schema migration is needed.

## Glossary endpoints

All glossary endpoints require a login session cookie.

* `POST /glossaries` creates a glossary and returns `201`.
* `GET /glossaries?offset=0&limit=100` lists glossaries ordered by ID. The maximum page size is 1000; add `domain_id`, `parent_id`, or `roots_only=true` to filter. Private glossaries are listed only for their owner, exact-domain Stewards, Lead Data Stewards, Data Domain Owners and admins.
* `GET /glossaries/{glossary_id}` reads one glossary; any existing glossary is readable by signed-in people; missing IDs return `404`.
* `GET /glossaries/{glossary_id}/children` lists readable child glossaries by name.
* `GET /glossaries/{glossary_id}/ancestors` returns root-first breadcrumbs (`items`) and `truncated` when a depth or cycle bound stops traversal; unreadable ancestors are omitted and truncate the chain.
* `GET /glossaries/{glossary_id}/terms?owner_id=&status=draft|published&offset=0&limit=25` pages the glossary's terms (`items`, `total`, `offset`, `limit`; max limit 200).
* `PUT /glossaries/{glossary_id}` replaces its name, description, domain, and glossary owner.
* `DELETE /glossaries/{glossary_id}` deletes it and returns `204` with no body; it returns `409` while the glossary has child glossaries or business terms.

Create and update requests use this shape:

```json
{
	"name": "Customer glossary",
	"description": "Customer vocabulary",
	"domain_id": 10,
	"glossary_owner_id": 1
}
```

Responses include those fields plus `id`. The domain and glossary owner must exist. Private glossaries and all their Business Terms are visible only to the Glossary Owner, administrators, or users assigned Steward, Lead Data Steward or Data Domain Owner in the glossary's exact domain. Responsibility in another or parent domain and Business Term ownership alone grant no private-glossary read access. Catalog mutations require an active Steward, Lead Data Steward, or Data Domain Owner responsibility in the exact domain, or admin authority. Glossary ownership alone does not grant management rights; admins may assign or transfer ownership.

Missing glossaries return `404`, denied operations return `403`, invalid input returns `422`, and conflicting writes return `409`. Apply the current PostgreSQL baseline before using these endpoints.

## Business Term endpoints

All Business Term endpoints require a login session cookie.

* `POST /business-terms` creates a business term and returns `201`.
* `GET /business-terms?glossary_id=20&offset=0&limit=100` lists terms ordered by ID. `glossary_id` is optional; the maximum page size is 1000.
* `GET /business-terms/{term_id}` reads one business term.
* Content writes use `PUT /business-terms/{term_id}/working`, then explicit publication of the saved revision. Archival uses `POST /business-terms/{term_id}/archive`; no direct update/delete adapter exists.

Create requests use this shape (optional `properties` list of `{name, value}`, `status` defaults to `draft`). Server-maintained `current` and `version` are response fields only; submitting them returns `422`:

```json
{
	"glossary_id": 20,
	"name": "Customer ID",
	"definition": "A unique identifier for a customer.",
	"business_term_owner_id": 1
}
```

The glossary and owner must exist and the glossary must be readable. A user
needs an active responsibility in the glossary's exact domain to create or edit
terms and manage term relationships; term ownership alone is not authority.
Publication, archive, and restore are limited to admins, Lead Data Stewards,
and Data Domain Owners. New terms default to drafts; creation also accepts
`status="published"` for these authorized publishers. Immediate publication uses
the same publication rules and revision history as the separate publish action,
in one transaction. Rejected publication leaves no new term or draft behind.
Admins may assign an owner at creation. No term deletion or ownership-transfer
API is exposed.

Missing terms return `404`, denied operations return `403`, invalid input or references return `422`, and conflicting writes return `409`. Apply the current PostgreSQL baseline before using these endpoints.

## OWL/RDF taxonomy import

Users with an active responsibility in the glossary's exact domain and admins
can validate and import a Turtle (`.ttl`) file using
`POST /glossaries/{glossary_id}/taxonomy-import/validate` and
`POST /glossaries/{glossary_id}/taxonomy-import`. Both accept multipart form data
with a `file` field and optional JSON-encoded `options` field. The upload limit
is 10 MiB. Apply the current PostgreSQL baseline first. Validation returns
counts, complete plan previews, diagnostics, resolved options, and a signed
`preview_token` when ready. Import requires that token in multipart form data,
with exactly the same file and options. It locks and revalidates saved state,
rejects a stale or changed preview, and writes all changes in one transaction.

Both endpoints run their synchronous glossary access, bounded upload reading,
Turtle parsing, validation, and import transactions in FastAPI's worker pool.
This keeps blocking work off the event loop while retaining request-scoped
database sessions and the existing preview, error, and rollback behavior.

`owl:Class`, `rdfs:Class`, and `skos:Concept` resources become glossary business
terms. Labels are selected from `skos:prefLabel` then `rdfs:label`; definitions
are selected from `skos:definition`, `dcterms:description`, then
`rdfs:comment`. English, untagged, then first available literals are preferred.
Missing names fall back to URL-decoded local names with a warning; missing
definitions receive a generated neutral definition with a warning.

`rdfs:subClassOf` maps to hierarchical `is_a`; `skos:broader` and reversed
`skos:narrower` map to hierarchical `broader`; `skos:related` maps to the
symmetric `related` type. Object properties and generic RDF properties become
distinct relationship types. Datatype properties are retained only as property
schema metadata. Domains and ranges are stored in `taxonomy_source_mapping`,
never converted into term relationships. Labels, comments and inverse labels
describe predicates, but do not determine identity.

Full source IRIs are persisted with their term/property bindings. Distinct IRIs
such as FOAF `familyName` and `family_name` get deterministic unique keys even
when local names normalize identically. Saved keys and bindings survive label
changes, added collisions, and repeat imports. No terms or predicates are
merged by label. Legacy name-only imports have no provenance to recover; this
migration does not guess or backfill their bindings. Canonical built-in
relationship keys can reuse compatible existing starter relationship types.

`owl:Thing` is the universal class: no business term is created, and its subclass
edges are omitted with a warning. Other unresolved assertion endpoints require
an explicit choice. Cross-glossary targets may map to readable, non-archived
terms; assertion subjects must remain in the selected glossary:

```json
{
  "skip_archaic_terms": true,
  "references": [
    {"source_uri": "https://example.org/External", "action": "map", "term_id": 42},
    {"source_uri": "https://example.org/Reference", "action": "create-reference"},
    {"source_uri": "https://example.org/Omitted", "action": "skip"}
  ]
}
```

Archaic status uses `vs:term_status "archaic"` and is included by default.
Create-reference produces a draft with a definition explicitly identifying the
external source; skip omits incident assertions. Saved mappings cannot be
remapped or skipped; repeating a previous create-reference choice reuses it.
No external ontology is fetched, including `owl:imports`.

Diagnostics distinguish `syntax`, `mapping`, `unsupported`, and `information`,
and include subject, predicate, object, source IRI and resolution. Equivalence,
restrictions and other unsupported statements are warned and skipped, not
merged. Only RDF parsing failures use `invalid_rdf`; unresolved references and
policy conflicts use `mapping_conflict`. Hierarchy cycles still block import.
Duplicate and previously imported assertions are skipped, including assertions
with pending retirement and retired assertions (with an explained warning);
reimport does not publish, cancel, or reopen reviewed retirements. Retired
predicate mappings remain reusable as metadata, but never accept new assertions.
New terms and assertions remain drafts. Existing reviewed term content and
relationship-type settings are not overwritten.

Generate only the importer client contracts with
`cd client && npm run generate:taxonomy-import-types`. The generator also accepts
`OPENAPI_SCHEMA_PATH` for a fresh local FastAPI OpenAPI export rather than a
running server's schema. Regression tests use the clearly marked synthetic
`tests/fixtures/foaf_style.ttl` for external-reference edge cases, and the unchanged
user-supplied FOAF Turtle file in `tests/fixtures/foaf.ttl`, retrieved from
the pinned source
<https://gist.githubusercontent.com/baskaufs/fefa1bfbff14a9efc174/raw/389e4b003ef5cbd6901dd8ab8a692b501bc9370e/foaf.ttl>.
Its SHA-256 is `3bb63097042f217c14e63c7642d3bec61ca0d664d080eb79ea7a83c9e29bda6a`.
Exact-file tests verify 15 classes, 62 properties (33 object, 27 datatype,
2 generic RDF), distinct family-name IRIs, omission of `owl:Thing` edges,
unsupported equivalence diagnostics, opt-in archaic skipping, and repeat imports.

## Relationship endpoints

The PostgreSQL baseline includes `relationship_type`, `business_term_relationship` and the unique key on `business_term (id, glossary_id)`. Apply the baseline before using these endpoints.

Relationship types (an active responsibility in the glossary's exact domain or admin authority is required to write; anyone who can read the glossary may read, others get `404`):

- `GET|POST /glossaries/{id}/relationship-types`
- `GET|PUT /glossaries/{id}/relationship-types/{type_id}` (`PUT` needs `If-Match`)
- `POST .../{type_id}/retire` and `.../restore` (need `If-Match`)

### Starter relationships

`GET /glossaries/{id}/relationship-types/starter-kit` returns the fixed server-side
definitions for the confirmation dialog. `POST` to the same URL (no request body)
adds missing glossary-local types. Both require an active responsibility in the glossary's exact domain or admin authority.
The client uses `/api` via the existing proxy. No schema migration is required.

The defaults are:

| Key | Label | Inverse label | Hierarchical | Acyclic | Allow self |
| --- | --- | --- | --- | --- | --- |
| `is_a` | is a kind of | has subtype | true | true | false |
| `part_of` | is part of | has part | true | true | false |
| `derived_from` | is derived from | is source of | false | false | false |
| `related_to` | is related to | is related to | false | false | false |

These flags are starter policy, not universal semantic rules. The kit does not
create term assertions or infer symmetry/reverse assertions. Existing active or
retired keys are never changed or reactivated; other glossaries may use the same
keys independently. New records use ordinary creation defaults and authenticated
actor metadata. As with manual creation, no telemetry/audit event is invented.

The response contains `results` (each with `key`, `relationship_type_id`, and
`outcome`: `created`, `existing_active`, or `existing_retired`), `created_count`,
and `skipped_count`. One transaction installs the kit atomically, with a glossary
lock serializing simultaneous kits and the existing unique key protecting
inserts. Expected key conflicts use savepoints; unexpected failures roll back
the whole operation. Retrying is safe. The page retains filters/pagination and
mounted relationship pickers refresh their glossary-local lists after success.

Term relationships (an active responsibility in the subject term's exact domain or admin authority is required to write):

- `GET /business-terms/{id}/relationships?direction=outgoing|incoming|both&include_retired=false&offset=0&limit=50`
- `POST /business-terms/{id}/relationships` with `relationship_type_id` and `object_term_id`
- `GET|PUT|DELETE /business-terms/{id}/relationships/{rid}` (`PUT`/`DELETE` only on drafts, with `If-Match`)
- `POST .../{rid}/retire` and `.../restore` (cancel a pending retirement; `If-Match`)
- `GET /glossaries/{id}/relationships?direction=outgoing|incoming|both&state=&relationship_type_id=&subject=&target=&offset=0&limit=50` (paginated overview; outgoing = owned by the glossary, incoming = cross-glossary assertions pointing into it; returns `{items,total,offset,limit}`; unreadable glossary is `404`)
- `GET /business-terms?q=&archived=false` (name search used by the target picker)
- `GET /business-terms/{id}/revisions/{rid}/relationships` (assertions introduced or retired by that exact revision)

Relationship changes are proposals carried by the subject's working revision (created on demand). Readers see only published assertions between non-archived terms; publishing the exact working revision publishes drafts and applies pending retirements in one transaction, and discarding it drops them. Every proposal bumps the term `row_version`, so a publisher holding a stale ETag gets `412`. Statuses: self-links, cycles, unreadable or missing objects and types from another glossary return `422`; duplicates, archived terms, retired types and edits of published assertions return `409`; missing or stale `If-Match` returns `428`/`412`. Duplicates are also blocked by a unique key on active assertions; hierarchy writers are serialised by a lock on the type row (lock order: type, term, relationship).

Limitations: no approval engine or immutable audit table (mutations are not written to `marketplace_activity`); authority follows exact-domain responsibility and admin policies; non-managers do not see retired rows in a revision delta; terms without revision pointers (legacy rows) cannot receive relationships.

## Relationship graph endpoints

`GET /business-terms/{id}/graph` is a read-only, term-centered view of **published** relationships (no migration; it uses the existing `ix_relationship_outgoing`/`ix_relationship_incoming` indexes). There are no graph mutation endpoints.

Query: `depth` (1–3, default **3**), `direction=both|outgoing|incoming`, `relationship_type_ids` (repeatable, max 50), `node_limit` (3–500, default 100), `edge_limit` (1–1000, default 200), `cursor`. Out-of-range values return `422`.

Response: `mode=term_neighborhood`, `root_id`; `nodes` (`id`, published `name`, `definition_preview`, `glossary_id`, `glossary_name`, `published_revision_id`, `distance_from_root`, `is_root`, `more_neighbors`); `edges` (relationship `id`, `source_term_id` = subject, `target_term_id` = object, `relationship_type_id`, `type_key`, `type_label`, `type_inverse_label`, `owning_glossary_id`, `direction` relative to the root: `outgoing|incoming|indirect`); `limits`; `truncation` (`truncated`, `reasons`, `next_cursor`). No duplicate root or node-distance compatibility fields are returned.

Rules: the root must exist, be readable, non-archived and published, otherwise `404` (indistinguishable). The root is always returned, even without edges. Only published assertions between readable, published, non-archived terms are traversed, for every caller including admins and owners, so working drafts, pending drafts, retired assertions and unreadable terms never appear and are never traversed through. Names and definitions come from the published revision. `more_neighbors` counts authorized, visible incident assertions (same direction and type filter) not included in the response, so the client can offer "expand" without learning about hidden edges. Nodes are terms only; predicates are never nodes.

Traversal is level-by-level breadth-first search with batched indexed endpoint queries and visited-node tracking. Shortest-hop distances count persisted assertions, not predicate boxes or D3 line segments. After traversal, authorized assertions between reached terms are included, including between third-hop boundary nodes, without adding fourth-hop nodes. Type filters apply throughout; explicit direction controls traversal and excludes newly induced opposite-direction root assertions. Assertions are ordered by BFS level/id, followed by induced boundary assertions. Pages are self-contained (every edge endpoint appears on the same page) and respect page-level `node_limit` and `edge_limit`. `next_cursor` is opaque and bound to the root, depth, direction and type filter (`422` on mismatch).

`GET /glossaries/{id}/graph` is a separate complete-glossary operation, not a neighborhood of the first term. Query: `page_size` (1–500, default 200), opaque `cursor` (bound to the glossary). It enumerates all readable, non-archived canonical terms with published revisions, including isolated terms, then all published incoming/outgoing assertions incident to those terms. Cross-glossary endpoint nodes are included only as necessary; their unrelated assertions are not expanded. Unreadable glossaries return `404`.

Glossary response: `mode=glossary_model`, `glossary_id`, `root_id=null`, shared `nodes`/`edges`, authorized `total_nodes` (including boundary endpoints), `total_edges`, `page_size`, and `truncation`. Nodes have `belongs_to_selected_glossary`, `is_external_context`, `is_root=false` and `distance_from_root=null`. Edge direction is relative to glossary membership (owned subject = outgoing, otherwise incoming). Owned nodes are keyset-paged first, then assertions, with both endpoints returned on every assertion page. Deduplicate by canonical ids across pages. A cursor always means **loading is not complete**.

Both operations apply the established graph lifecycle policy, including published revision content while a working draft exists. No new lifecycle selector is added. There is no total node, edge or scan cap. Term traversal still has a maximum selectable depth of three and page-level budgets with continuation. Pages are not snapshot-consistent if content changes between requests, and term pages re-run the bounded-depth traversal (large neighborhoods can be expensive). The client retrieves every page, reports progress, checks glossary totals, and renders only after completion; a failed page or mismatched glossary totals produces an incomplete/retry state rather than claiming completeness. It cancels obsolete requests on route changes. Glossary nodes use dashed borders and inspector/list labels for external context; no default term is selected. Term mode keeps the root selected/highlighted and retains explicit one-hop expansion controls for further exploration.

If an eligible endpoint cannot be resolved during a page read, the API returns `409` with a retry message instead of silently dropping its assertions. Term cursors beyond the current traversal return `422`.

## Integrated validation, fixtures and migration procedure

### Permission rules (as implemented)

| Operation | Allowed |
| --- | --- |
| Read glossary, terms, types, relationships | Public: all signed-in humans. Private: glossary owner, exact-domain governance team or admin. Missing or unreadable records return `404`; independent agents retain their scope. |
| Write term content and working draft | Active responsibility in the term's exact domain, or admin. |
| Publish, archive, restore a term | Admin, Lead Data Steward, or Data Domain Owner in the term's exact domain. |
| Create/retire a relationship | Active responsibility in the **subject** term's exact domain, or admin; the object only needs to be readable (cross-glossary targets keep the subject glossary as owner). |
| Relationship types | Active responsibility in the glossary's exact domain, or admin. |
| Graph read | Any reader of a published, non-archived root; only published assertions between readable terms. |

Ordinary reads (term, graph, relationship tables) never return working-draft content; drafts are visible only to those who may edit the term. Responsibilities apply only to their exact domain and are not inherited through the domain hierarchy.

### Migration procedure

The fresh PostgreSQL baseline includes Business Term revisions, properties,
publication pointers and relationship tables. Always validate against a
disposable or development database first:

```bash
cd server
DB_NAME=marketplace_test uv run alembic upgrade head
DB_NAME=marketplace_test uv run alembic check
```

Historical MySQL backfill revisions are not part of this fresh-database workflow.
The baseline refuses destructive downgrades once business data exists; use
fixture-owned empty schemas to verify downgrade/re-upgrade behavior.

### Development fixtures and integrated tests

The complete development entry point now requires migrations at the current head,
then commits the initial John Doe Administrator (`john.doe`,
`john.doe@example.test`), registers the effective local PostgreSQL database through the
existing Source System services and waits for successful persisted discovery
before any reference seeds. No manual registration or SQL role promotion is
needed on an empty database. See the [initialization and bootstrap instructions](../docs/demo-data.md#load-and-verify-the-demo).

```bash
uv run --no-sync alembic upgrade head
uv run --no-sync python -m scripts.seed_reference_data --development-database marketplace --confirm
```

Expected initial terminal output begins:

```text
Initial Administrator committed. Login: john.doe
Generated password: <generated-password-save-securely>
Save this password securely; it will not be displayed again.
Local PostgreSQL Source System committed (code marketplace).
Bootstrap scan <run-id> succeeded: <count> Assets persisted before remaining seeds.
CDEs: ...
```

Do not redirect the initial password into persistent logs. Reruns print
`password unchanged`, reuse the stable source/Asset identities and do not rotate
credentials. Configuration is the backend's existing parsed SQLAlchemy URL from
`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` (`.env`, with environment
overrides); no second connection-string parser is introduced. New local connections
use the backend driver development TLS negotiation (`preferred`, without
certificate verification); explicit settings on existing connections are retained. A nonblank PostgreSQL
password and the existing `ENCRYPTION_KEY` are required. Discovery executes in a
bounded child process through `run_source_system_sync`; `--bootstrap-scan-timeout`
sets its maximum duration (300 seconds by default). Failed/partial scans and
identity collisions stop subsequent phases with a nonzero exit code. Recovery
keeps already committed progress; reconcile account conflicts with an authorized
Administrator and rerun after correcting configuration. Successful discovery is
reused by the Product phase, preserving all existing reference seed coverage.

`scripts/seed_reference_data.py` creates 10 core insurance group domains and 60
synthetic people (six per domain): one functional owner, one Lead Data Steward
and four Data Stewards. Ownership remains on `domain.functional_owner_id`;
all six roles are represented by `user_domain_responsibility` records, with the
functional owner's `data_domain_owner` responsibility synchronized to the domain
owner field. User accounts retain the platform role `guest`; these domain
responsibilities do not grant account-wide permissions. The domain stewards API
exposes the owner and five steward assignments.

The same entry point also creates 25 public business glossaries, 200 business
terms (20 per domain), all four existing Starter Kit types in each glossary
(100 glossary-local definitions), and 186 meaningful term relationships.
Vocabulary and directed graph definitions live in `scripts/reference_catalog.py`.
Every term participates in the graph; each domain has at least five hierarchical
and ten associative relationships, including at least two cross-glossary links.
Optional cross-domain relationships are not seeded.

The same transaction also creates the 40 Use Cases defined in
`scripts/reference_use_cases.py`, four per domain, and 199 links to the listed
existing Business Terms. The supplied case classifications total **23 Offensive
and 17 Defensive**, preserved by explicit product decision rather than changed
to 20/20. Within each domain, the first two cases are `active`, the third
`proposed`, and the fourth `retired`: totals are 20/10/10. Ownership is assigned
in order to the existing Domain Owner, Lead Data Steward and first two Data
Stewards; all retain their existing global account roles.

Use Cases have no technical-key field: identity is domain + display name.
The seed preserves existing descriptions, objectives, values, statuses and
unrelated term links, adds only missing requested links, and refuses ambiguous
names or conflicting ownership. It never recreates Domains, Users or Business
Terms to link them. Rerunning creates no additional Use Cases or associations.

The Lead Data Steward owns all glossaries in their domain. The four Data
Stewards own five terms each. These are the existing ownership fields, not new
responsibility records or global account roles. Neither glossaries nor terms
have technical-key columns: seed identity is domain + glossary name, then
glossary + term name. No technical Assets or new relationship types are invented
for business concepts.

Starter Kit `is_a` stores subtype to supertype; `part_of` stores part to whole.
`related_to` stores one directed association with an inverse label. There is no
`groups` type; broad-to-narrow wording is represented by existing inverse labels
(`has subtype` / `has part`), never a reversed assertion or a duplicate row.
Retired/customized types and archived endpoints are preserved; unsupported
candidates are reported with source, predicate, target and reason.

Only `published` and `draft` term statuses exist: the first 16 terms per domain
are published through the term publication service and the remaining four are
drafts (80%/20%). No review status is invented. Relationship changes travel with
their subject's working revision; graph reads show published relationships
between published terms, while owners can also see drafts through the existing
relationship APIs. Existing terms are never automatically republished: if a
missing relationship is restored for one, its proposal remains in the working
revision for the owner to review. Manually retired relationships stay retired.

Run only against a local development/demo database. Both flags are required:
`--development-database` acknowledges the exact configured database name, and
`--confirm` authorizes writes. For the local database named `marketplace`:

```bash
uv run alembic upgrade head
uv run python -m scripts.seed_reference_data --development-database marketplace --confirm --source-system-code marketplace
```

The 60 reference governance accounts use the development-only password `fixture-password`,
usernames matching their email prefix (for example `emma.vandijk`), unique
fictional names and `@example.test` emails. Never run this seed in production.
The Domain model has no technical-key
field; keys organize the definitions only. Names use `firstname`/`lastname`, enabled accounts use `is_disabled=false`, and
timestamps use the existing model defaults. These reference accounts use the platform `guest` role, with
domain-specific roles stored as responsibilities. The approved
Use Case/term and Data Product/Use Case association migrations must be applied.
Because a Domain requires an existing owner, users are inserted before domains,
then memberships and stewardship are assigned, all in one transaction.

The seed is create-only and repeatable: existing domain descriptions, passwords,
ownership and unrelated data/relationships are never overwritten. Conflicting
names, identities, glossary/term ownership or domain responsibilities abort the whole
transaction with an explicit error. In particular, an existing same-name domain with a
different owner requires manual reconciliation, not automatic takeover. Missing
reference users/assignments can be restored if they do not conflict. Do not
combine this dataset with the International-only demo fixture below: their
different ownership/role distributions intentionally conflict.

Glossary creation, Starter Kit installation and exact-revision publication
support an internal `commit=False` option so the seed can coordinate one atomic
transaction. Default service and HTTP transaction behavior is unchanged. A late
failure rolls back domains, users, vocabulary, revisions and relationships.

#### Critical Data Element demo phase

After the reference catalogue commits, the reference CLI invokes
`scripts.seed_critical_data_elements` in its own atomic transaction, after bootstrap
discovery and before Product allocation. `scripts/reference_cdes.py` declares 40 domain designations (four per domain)
and eight enterprise examples using the existing scoped Term names and reference users.
No vocabulary, account or responsibility is invented or changed.

The central CLI reuses the bootstrap John Doe Administrator by default for all 48
examples. `--cde-administrator-username` can select another existing authorized
Administrator. The standalone CDE command still requires `--administrator-username`
for its eight enterprise examples and never creates or elevates an account.
Do not promote reference Guest accounts. Existing designations are preserved using
the Term/scope natural key, including NULL enterprise scope and retired records.
Both CLIs reject production mode. See [Demo CDE seeds](../docs/demo-cde-seeds.md)
for exact commands, planned distributions, test evidence and browser screenshots.

#### Final ODCS Data Use Contract stage

The reference CLI finishes with `scripts.seed_data_use_contract_odcs`, after
classifications and optional Data Issues. It reuses published releases, physical
metadata and copied owners to create immutable consumer requests, owner addendums
and approvals through production services. Completed native seed receipts are
verified and preserved on rerun; inconsistent/partial histories stop for review.
See [architecture, scenarios, commands and verification](../docs/demo-data-use-contract-odcs-seeds.md).
Standalone optional metadata/DQ extensions should precede the standalone ODCS
command. No source grants or implemented access are created.

#### Domain-owned demonstration Data Products

After the vocabulary/Use Case and CDE phases commit, the central entry point
runs `scripts/seed_data_products.py`, reusing the successful real bootstrap scan.
Direct callers without a scan ID still run discovery first. The scan inventories
the actual Marketplace database; its domainless technical Assets are not Product
outputs. No business values are read.

The reference Product phase creates the ten domain DAP registrations and **47
synthetic table outputs** in dedicated `*_reference` catalogues, with typed Columns
and explicit containment. These reuse the existing domain-specific technical
metadata definitions, separately from the 100 tables reserved by the later
20-Product domain seed. The 15 reference Product definitions retain their
individual output counts and existing publication workflow.

Only active discovered Tables on active Source Systems in the Product's exact
Data Domain qualify. Missing Source Systems, unassigned Data Domains and other
domains are ineligible; the seed never reassigns a real discovered Asset's source.
Existing memberships are checked against the same rule before any Product writes.
Reruns preserve valid memberships and reject invalid legacy compositions for
explicit development rebuild rather than silently retaining or replacing them.

Allocation ranks keyword matches in names/descriptions and qualified-name context,
then stable identity. Existing family claims and one reservation set prevent
unrelated Products from sharing outputs. The complete allocation plan must pass
before Products or links are written; source-governance and membership locks
protect the Product transaction, and failures roll it back together. Domain
registrations and synthetic inventory are committed prerequisite phases.

Products use domain + name identity, required domain-owner accountability,
`subject-oriented` type, nominal `daily` frequency, and `certification_status=false`.
No production availability or service level is claimed. Each definition includes
the explicit synthetic/non-production disclaimer. Existing lifecycle values map
to **6 published, 4 design (draft), 3 build (closest pre-release/review stage),
2 retired**. There are no separate product steward/contact, technical-key,
version, classification or delivery-method fields; none are invented.

The seed adds the listed Use Case and Business Term links through shared services
without recreating endpoints. Business Term links are **draft proposals** in
their existing working revisions, visible to term managers until reviewed and
published. Existing terms or drafts are never auto-published or overwritten.
Retired links and pending retirements are preserved and reported.
Existing product content/status/ownership and valid asset assignments are kept.
Only missing assets/links are added; ineligible, foreign-source, ambiguous or
overfull compositions stop with an explicit report, never automatic removal.
Rerunning refreshes scan timestamps/history but does not reshuffle compositions.

PostgreSQL regression tests use rollback-isolated transactions in an already migrated
isolated test database; they never reset the development database:

```bash
DB_NAME=marketplace_test uv run pytest tests/scripts/test_reference_data.py tests/scripts/test_reference_data_mysql.py tests/scripts/test_data_product_seed.py tests/scripts/test_data_product_seed_mysql.py
```

`pg_0005_reference_data` installs the required technical metadata metamodel: Asset types, relationship definitions and canonical attribute types. The optional `scripts/seed_default_metamodel.py` restores missing shipped defaults; it is idempotent and create-only, preserves administrator edits/custom types and creates no Assets. Review this explicit data change before using it on an existing installation. Database-to-table/view containment is included in the baseline; discovery validates edges against the active metamodel.

```bash
uv run python -m scripts.seed_default_metamodel
```

`scripts/seed_unity_catalog_demo.py` creates a fictional Databricks Unity
Catalog source system and a customer analytics catalog with Bronze CRM, Silver
CRM and Gold Marketing schemas. It uses the connector's canonical mappings and
the shared source-sync persistence helpers, seeds only structural `contains`
relationships, and creates no connection settings or lineage. The seed is
idempotent and accepts any configured non-production database name, including `marketplace`.
Both seed commands require `--database-name` to exactly match `DB_NAME` and
`--confirm` to authorize writes; no `_dev` or `_test` suffix is required:

```bash
DB_NAME=marketplace uv run --no-sync python -m scripts.seed_unity_catalog_demo \
  --database-name marketplace --confirm
```

The same seed fills missing descriptions for every declared catalog, schema,
table and column, preserving existing descriptions and unrelated metadata.
See [demo Asset descriptions](../docs/demo-asset-descriptions.md) for the
optional connected Unity Catalog comment phase, preservation rules and validation.

Run the separate column-lineage seed **after** the metadata seed:

```bash
DB_NAME=marketplace uv run --no-sync python -m scripts.seed_unity_catalog_demo_lineage \
  --database-name marketplace --confirm
```

This step reuses the existing source-system identity and connector-qualified
column names. It adds only generic `data_flow` relationships, directed
Bronze CRM -> Silver CRM -> Gold Marketing, through the shared relationship
upsert. It creates no Assets, containment edges, table-level lineage, connection
settings or transformations. The existing Data Flow metamodel and its allowed
column-to-column pair are required; administrator restrictions are preserved.
Missing, ambiguous, archived or non-column endpoints fail the transaction rather
than creating replacement Assets. Repeated runs reuse relationship identities.

The declarative mappings cover direct copies, renamed fields, multi-source
derivations and analytical aggregates. Relationship `metadata_json` records
`source=unity_catalog_demo` and `mapping_kind` (`direct`, `renamed`, `derived`,
`aggregated`); these describe dependencies, not executable formulas. Fact foreign
keys may depend on Silver business identifiers. Generated row keys, SCD fields,
processing timestamps and calendar attributes intentionally have no source edges.
Consent comes from Silver customer preferences; unsupported address, conversion
value and realized opportunity value mappings are intentionally absent.

Run rollback-isolated regression coverage against an already migrated PostgreSQL test
database (never the development application database):

```bash
DB_NAME=marketplace_test uv run pytest tests/scripts/test_unity_catalog_demo_seed.py tests/scripts/test_unity_catalog_demo_seed_mysql.py tests/scripts/test_unity_catalog_demo_lineage_seed.py tests/scripts/test_unity_catalog_demo_lineage_seed_mysql.py
```

`scripts/dev_fixtures.py` seeds Customer, Party, Account, Product, two same-name `Customer` terms in different glossaries, incoming/outgoing and cross-glossary relationships, a Private glossary whose term is hidden from unrelated readers, a published term with a separate working draft (new text, property and draft assertion), an isolated term, cyclic ordinary associations, a rejected hierarchy cycle and a 25-spoke high-degree hub. Terms and relationships are created through the API, so publication and authorization rules apply.

```bash
DB_NAME=marketplace_dev uv run python -m scripts.dev_fixtures --confirm   # refuses unless DB_NAME ends in _dev/_test
```

Fixture users are `fx_admin`, `fx_steward`, `fx_reader`, `fx_private_owner` (password printed by the script). `tests/relationships/test_integration_mysql.py` runs the same fixtures and verifies relationship identity across edits/renames, published-vs-draft coexistence, same-name isolation, table/graph consistency, publication policy, private-glossary filtering (including `more_neighbors`), concurrent duplicate prevention, archival and graph limits/cursors. Run it with the other PostgreSQL tests against an empty database named `*_test`.

Run database-resetting and migration tests sequentially. The relationship tests
clear all mapped catalogue tables through `tests/mysql_test_data.py`, then
reinitialize the required Asset metamodel and confidentiality definitions.
The migration-owned Agent admission lock is preserved; active generation
leases are cleared with the catalogue records.
Deleting only Users and Domains leaves dangling Product owners and can break
later migration backfills. The reset helper refuses non-PostgreSQL connections and
databases without the `_test` suffix, and always restores foreign-key checks.
Development fixture relationships must satisfy both glossaries' cross-glossary
settings; unexpected rejected links fail fixture creation explicitly.

The separate `scripts/international_domain_fixtures.py` script creates five demo
accounts for the existing `International` domain: one Domain Owner, two Lead
Data Stewards and two Data Stewards. Steward roles are domain-scoped; the four
stewards retain the global `guest` account role. All five accounts use the
development-only `fixture-password`. Run it only on an isolated development or
test database; it refuses other database names and refuses partial fixture
state.

```bash
DB_NAME=marketplace_dev uv run python -m scripts.international_domain_fixtures --confirm
```

### Remaining limitations

- No approval engine; publication is limited to admins, Lead Data Stewards, and Data Domain Owners, with exact-revision publication.
- `marketplace_activity` is not an immutable audit log, and relationship/revision mutations are not written to it.
- Graph pages re-run the traversal and are not snapshot-consistent; the explorer shows published content only.
- Legacy non-current term copies need manual reconciliation; legacy terms without revision pointers cannot receive relationships.
- Browser-level (Playwright) tests of the D3 canvas are not included; the canvas is covered by type-check, build and model/page tests with the canvas stubbed.

## Source-system synchronization persistence

The PostgreSQL baseline includes three generic synchronization tables alongside
Source systems and Assets:

- `source_system_connection`: at most one connection per Source system, with
  separate host/port/database/user fields, non-secret JSON options, optional
  ciphertext, credential version and sanitized connection-test diagnostics.
- `source_system_sync_schedule`: at most one schedule per Source system,
  disabled by default, with UTC as the default timezone.
- `source_system_sync_run`: many runs per Source system, with native trigger
  and status enums, scope, lifecycle timestamps, zero-initialized counters
  and sanitized error fields.

All three use the shared model timestamps and restrictive Source system foreign
keys. Deactivation does not remove configuration, history or discovered Assets.
Secured connection, manual synchronization, history and schedule configuration
routes are available. The API supervises a scan-worker child by default. That
child executes queued work and runs scheduling in an independent background
thread; neither runs inside the API process.

Connection write schemas accept a write-only `SecretStr` password, excluded
from dumps and representations. Omitting it preserves existing credentials;
explicit null is rejected. Non-secret patches cannot accept a password.
The standalone `app/core/credentials.py` component uses authenticated Fernet
encryption with the configured key and returns decrypted values as `SecretStr`.
It never accesses a database, logs secrets, or generates keys.
`app/source_systems/connection_service.py` implements admin-only reads, upserts,
non-secret patches, password replacement and soft-disable, using one transaction
per write. Password replacement increments `credential_version`; omission
preserves both ciphertext and version. Writes serialize on the Source system
row to prevent lost credential-version increments. Connection settings must
match a registered connector/source pairing. Read schemas never include passwords or ciphertext and expose
`credentials_configured` instead. The PostgreSQL connector can test a source
connection through the health endpoint and persists its sanitized last-test status.
Do not persist raw driver exceptions,
credential-bearing URLs or decrypted secrets in diagnostics, options or run
scope. The execution service produces sanitized messages before
writing either diagnostic field. Configuration/password changes clear stale
connection-test diagnostics.

MySQL options are a strict allowlist: positive integer `connect_timeout`,
`read_timeout` and `write_timeout`, `charset` (`utf8mb4`, `utf8`, `ascii`, or
`latin1`), an absolute local `ssl_ca` path without traversal, and boolean
`verify_server_certificate` (default true), `include_system_databases` and
`include_view_definitions` (both default false). The last two control discovery,
not driver arguments. Unknown options, driver commands, credential fields and
connection URLs are rejected. CA paths are local files read by the source driver;
deployment filesystem permissions must restrict access appropriately.

PostgreSQL options allow only `connect_timeout` (seconds, default 10),
`statement_timeout` (milliseconds, default 30000), optional `schemas`, and
`include_view_definitions` (default false). Each external PostgreSQL operation
has a client-owned deadline using the saved statement timeout as well as the
server-side timeout. On deadline, shutdown or lost ownership, the driver closes
its local connection without waiting for the source to acknowledge cancellation.
`POSTGRESQL_SCAN_TIMEOUT_SECONDS` bounds the complete source connection lifetime
(default 300 seconds; supported range 0.1–3600). Successful queries and worker
heartbeats cannot reset that deadline.

Shared discovery DTOs reject free-form fields over 64 KiB of UTF-8, records over
256 KiB of serialized JSON, nesting deeper than 16 levels, and batches over
4 MiB. PostgreSQL additionally uses bounded SQL projections for comments,
default expressions and view definitions before transfer, and server-side
cursors instead of buffering entire result sets. Oversized values fail discovery
rather than silently truncating meaning or certifying an empty population.
`POSTGRESQL_SCAN_MAX_METADATA_BYTES` bounds cumulative accepted source-row JSON
(default 64 MiB; range 1 KiB–512 MiB), and local schema/key collections are capped
at 4 MiB. Failed or cancelled scans preserve retained Assets and never finalize
missing detection. Operators of larger catalogues should narrow the schema scope
or deliberately configure a larger bounded scan allowance.

Schedule creation validates that interval and cron are mutually exclusive and
that an enabled schedule has exactly one expression. For a partial update,
first validate the stored state with
`SourceSystemSyncScheduleCreate.model_validate(schedule)`, then call
`SourceSystemSyncScheduleUpdate.resolve(current)` and persist only after
successful validation of the merged result. Explicit null clears an expression;
omitted fields remain unchanged. Interval values must be positive and timezones
must be valid IANA names. Cron expressions must have five fields and a reachable
occurrence within eight years.
These cross-field rules are schema-level, not database CHECK constraints.

Run the focused persistence tests against an isolated PostgreSQL 16+ database:

```bash
DB_NAME=marketplace_test uv run pytest tests/source_systems/test_source_system_sync_models.py tests/source_systems/test_source_system_sync_schemas.py tests/source_systems/test_source_system_sync_mysql.py
```

Use the [baseline migration tests](migrations/README.md) for the shipped revision
workflow. Feature-specific downgrade revisions have been removed. Run these
schema-resetting tests sequentially against an isolated PostgreSQL database;
never use the development application or production database.

## MySQL technical metadata connector

`MySQLMetadataConnector` implements the shared connector interface for MySQL 8
using the existing `mysql+mysqlconnector` driver. Its constructor takes an
enabled `SourceSystemConnection` (or redacted `SourceSystemConnectionRead`),
a runtime `SecretStr` password from the credential component, and the stable
Source system code. It never decrypts credentials itself, uses a repository
Session, writes Assets, or persists a generated connection URL.

Create it through the framework:

```python
from app.connectors import DiscoveryScope, create_default_registry

connector = create_default_registry().create(
    "mysql",
    configuration=connection_configuration,
    password=runtime_password,
    source_system_code=source_system_code,
    batch_size=100,
)
result = connector.test_connection()
for batch in connector.discover(DiscoveryScope(databases=("sales",))):
    consume(batch)  # For persisted scans, use run_source_system_sync instead.
```

Each operation creates and disposes a dedicated synchronous source engine with
`URL.create`, `NullPool`, pre-ping, disabled SQL echo and hidden SQL parameters.
Default connect/read/write timeouts are 10/30/30 seconds. `test_connection`
executes `SELECT 1`, checks the MySQL 8 version, and reports numeric version,
latency and safe status. Driver errors are translated by numeric error code
without returning their text, host information or credentials.

Supported SSL modes are `disabled`, `preferred`, `required`, `verify_ca` and
`verify_identity`. Unspecified mode requires TLS with certificate and identity
verification by default. Except for `disabled`/`preferred`, a non-empty session
TLS cipher is required; plaintext fallback is rejected. Verification modes
cannot be combined with `verify_server_certificate=false`. Only explicitly
allowed options are adapted into driver arguments.

Discovery emits databases, tables, views and columns from INFORMATION_SCHEMA.
MySQL schemas are database aliases, not duplicate schema Assets. Database/schema
scope filters intersect; a scope database list overrides `database_name`, while
an omitted list uses that configured default (or all visible databases if null).
An empty list selects no databases. The system databases `information_schema`,
`mysql`, `performance_schema` and `sys` are excluded unless
`include_system_databases=true`; normal source privileges still apply.
Explicitly requested, non-excluded databases that are not visible cause a
sanitized permission error rather than an apparently successful empty scan.

Qualified names are `mysql://{source_system_code}/{database}/{object}/{column}`,
with each path segment percent-encoded independently. The source exposes no
stable object IDs, so `external_id` is a deterministic SHA-256 digest of that
qualified name. This avoids case/accent-insensitive catalogue identity
collisions; renames are new source identities. MySQL does not permit a table and
view of the same name in one database. Their shared object namespace is
preserved, including exact identifier case as returned by the server.

Object pages and column pages use binary-name keyset ordering and a bounded
`batch_size` (1–1000). Column, key, index and view queries operate on groups of
tables rather than issuing per-table inspection calls. Columns preserve native
type text, precision, scale and nullability using the seeded attribute codes.
Rows are never read and `COUNT(*)` is never executed: reported table row counts
and data/index lengths are explicitly estimates from INFORMATION_SCHEMA.
Source comments are stored in source metadata, not curated descriptions.
Defaults, expressions and comments are JSON-safe; text metadata redacts the
runtime password and credential URL userinfo. View definitions are not even
selected unless `include_view_definitions=true`; definers are not collected.
Source DDL/comments can still contain other sensitive business content, so
protect catalogue access and enable view definitions only deliberately.

Table metadata contains ordered `primary_key`, `foreign_keys` (including
column-pair qualified names and referential actions) and `indexes` (including
uniqueness, expression/prefix, visibility and ordered columns). Disabling
`include_indexes` omits that metadata and its query. No key/index Asset types or
foreign-key relationship definitions are created. The current metamodel has no
foreign-key relationship type, so foreign keys remain metadata; adding explicit
FK edges requires an administrator-defined column-to-column relationship type
and later reconciliation support. Discovery emits `contains` relationships and
parent hints only when `include_relationships=true`.

The baseline reference data and the default metamodel support
`database → table` and `database → view` containment. Discovery itself never
changes metamodel definitions; orchestration validates every edge against the
configured generic relationship constraints.

All data batches have `is_complete=false`; only successful exhaustion emits an
empty final `is_complete=true` batch, after source resources are closed.
An optional `is_cancelled` callback is checked between batches; cancellation
emits an incomplete warning batch and closes the source. Source failures raise
safe connector exceptions and never emit a completion marker. Consumers that
stop early must close the iterator (for example with `contextlib.closing`).
Do not mark missing Assets after cancellation, exceptions or early termination.
Completeness covers the selected metadata visible to the source account, not
proof of global privileges or a DDL-consistent snapshot. MySQL filters metadata
by privileges and concurrent DDL can change it. Provision a dedicated metadata
account with consistent privileges for the whole configured scope; discovery
cannot detect objects that MySQL hides completely from that account.

Unit and real MySQL integration checks:

```bash
uv run pytest tests/connectors/mysql/test_mysql_connector.py
DB_NAME=marketplace_test uv run pytest tests/connectors/mysql/test_mysql_connector_mysql.py
```

The integration tests require the existing isolated MySQL 8 `_test` database,
create uniquely named fixture tables/views there, and drop only those objects.
No container tooling, production schema changes or new dependencies are needed.

## Metadata synchronization orchestration

Internal workers can call:

```python
from app.source_systems.sync_service import run_source_system_sync

result = run_source_system_sync(sync_run_id)
```

The run must already exist with status `queued`. Its optional `scope_json` is a
`DiscoveryScope` JSON object. This is an internal worker entry point, not an
authorization-bypassing API: the enqueue route requires the existing
Source system administrator role. Registry and Session factory injection support
isolated tests. PostgreSQL is currently the only supported reconciliation scope and
identity policy; future connectors must define their scope policy before enabling
missing detection.

The registry associates a connector factory with an explicit `SyncPolicy`
factory. PostgreSQL qualified-name parsing, identity hashing, database/schema synonym
handling, excluded system databases, parent identities and missing-scope rules
live in the PostgreSQL mapping module, not the generic orchestrator. A registered
discovery-only connector without a sync policy cannot run reconciliation.
All connector policies still use the existing generic Asset upsert, attribute
definitions and relationship validation services.

Claiming locks the Source system row, then the run row, checks for another
`running` run using a locking read, and atomically records `running`,
`started_at` and `heartbeat_at`. A competing claimant receives HTTP 409 and its
queued run is untouched. The claim commits immediately. A connection-scoped
PostgreSQL named lock fences execution across remote I/O without holding a repository
transaction. Each active scan needs one additional repository pool connection.
Expired heartbeats are failed by worker maintenance; they are never automatically
replayed. A still-live stale worker retains the execution lock until it exits
and cannot commit further batches after its run has been failed.

The service validates the active Source system and enabled, compatible
connection, snapshots redacted configuration, and decrypts the password only
at connector creation, after closing the repository transaction. The connector
retains the runtime secret only as needed to connect and sanitize source text.
No secret or raw warning/exception text enters run scope, logs or error fields.

Each batch uses its own repository Session/transaction. Assets are upserted
through `source_sync_service`, known active attribute definitions are applied,
then relationships are resolved and upserted through the existing generic
validation path. Assets, edges, counters, heartbeat and effective scope commit
together. No repository transaction remains open while advancing the remote
discovery iterator or closing it. A batch failure rolls back that whole batch,
retains previous committed batches and counters, and records a sanitized
`failed` result in a separate transaction.

PostgreSQL identities use the exact qualified name, represented by its deterministic
SHA-256 external ID to avoid catalogue collation collisions. Existing
qualified-name-only identities are reused rather than duplicated. Renames
produce a new Asset and make the old identity eligible for missing detection.
Description and display name are only initialized on creation; existing values
are passed as `UNSET`. Connector properties and reported attributes live under
`metadata_json._source_sync`, alongside any curated top-level JSON. Unknown or
inactive attribute codes stay in that source JSON but are not written as
attribute values. Structural name/type metadata may change; unrelated business
attributes are untouched. A previously reported structural attribute that is
now absent is cleared only when it is still a known, active definition; this
avoids retaining obsolete numeric precision/scale after a column becomes text.

New relationships carry `_source_sync` provenance. Existing manual edges are
not adopted or rewritten, curated JSON on owned edges is retained, and no
relationships are bulk-replaced or deleted. Parents must precede their columns,
and edge endpoints must be present in the current or a prior committed batch;
unresolved/forward-only endpoints fail the batch rather than being silently
discarded. Both parent hints and explicit edges are supported and deduplicated.
The MySQL connector satisfies this ordering.

Counters measure discovered Assets by type, created/updated/unchanged Assets,
new edges and **changed attribute definitions** (not individual multi-value
rows). Observation timestamps do not turn unchanged content into an update.
The baseline stores Asset discovery timestamps and run lifecycle timestamps with
microsecond precision using UTC-naive PostgreSQL timestamps: second-resolution
watermarks cannot distinguish rapid consecutive scans. The default metamodel
also includes the two external MySQL containment pairs.

After validation, `scope_json` contains `requested`, `effective` and sanitized
`warnings`. Effective scope records actual reported databases, included Asset
types and table/view/column flags. A configured default database is resolved
into the requested scope before discovery. Only successful exhaustion with a
completion marker **and no warnings**, including successful iterator cleanup,
permits missing detection for the whole request. Where a connector reports
explicit per-container coverage, only completed populations can certify
absence. Non-staged completion streams ID-ordered, locked candidates through
`unseen_asset_windows` and flushes history in bounded groups. All groups
commit together after the final lease check. Row locks last until transaction
end. The scanner restricts reconciliation by database qualified-name roots, Asset
types and source ownership; column ownership also distinguishes table/view
scope. An empty database scope marks nothing missing. Other databases,
excluded types, manual Assets, archived Assets and legacy Assets not yet adopted
by this orchestrator are never marked missing.

Warnings are retained as a fixed safe diagnostic and produce
`partially_succeeded`; an incomplete iterator also produces
`partially_succeeded` with `incomplete_discovery`. Both skip missing detection.
Failures, cancellation/status interruption and post-completion data also skip
it. Reappearance revives a missing Asset through the existing source helper.
Committed batches make retrying with a new queued run idempotent.

Validate against an isolated PostgreSQL database, sequentially:

```bash
DB_NAME=marketplace_test uv run pytest tests/source_systems/test_sync_orchestration_mysql.py
```

These tests include real-source discovery into the catalogue, concurrent claims,
failure/partial/warning and batch rollback cases, filtered missing detection,
curation preservation and migration upgrade/downgrade. Do not run them against
the application database.

## Source system operations API

All paths below are relative to `/source-systems/{system_id}` and require an
authenticated **administrator**, including connection reads, history and schedule
reads. Non-admins receive 403 and unauthenticated requests receive 401.

The create form also uses **POST `/source-systems/connection/test`** to test an
unsaved configuration. It requires an authenticated administrator and a write-only
password, reuses the registered connector and sanitized result handling, and
creates no Source system, connection, schedule or scan. It has no repository
transaction. Draft success is not written as a saved connection's health status.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/connection` | Redacted configuration; 404 if not configured |
| PUT | `/connection` | Create/replace configuration; omitted password preserves existing credentials |
| PATCH | `/connection` | Update safe non-secret fields |
| DELETE | `/connection` | Soft-disable, retaining credentials and discovered Assets |
| PUT | `/connection/password` | Replace password and increment credential version |
| POST | `/connection/test` | Test connectivity only; persist sanitized last-test status |
| POST | `/sync` | Durably enqueue a manual run; return **202 Accepted** |
| GET | `/sync-runs` | Newest-first history with `offset`, `limit` (1–100), optional `status` |
| GET | `/sync-runs/{run_id}` | Counters and status, strictly scoped to this Source system |
| GET | `/schedule` | Read configuration; 404 if absent |
| PUT | `/schedule` | Replace interval-or-cron configuration |
| DELETE | `/schedule` | Soft-disable and clear `next_run_at` |

Connection responses expose `credentials_configured`, never `password` or
`encrypted_password`. Password inputs are write-only in OpenAPI, excluded from
serialization/repr, and validation errors redact submitted values. Non-secret
patches reject password fields. A configuration example without credentials:

```json
{
  "connector_type": "mysql",
  "host": "mysql.example",
  "port": 3306,
  "database_name": "analytics",
  "username": "metadata_reader",
  "is_enabled": true
}
```

Provision the password separately over the secured write endpoint; a new
connection without credentials cannot test or enqueue. Health tests snapshot
the redacted settings, release the catalogue transaction before remote I/O,
then persist status under a short lock. A configuration/password change during
testing returns 409 rather than saving a stale result. Connection attempts
return HTTP 200 with `success=false` on source failures, using fixed messages;
credential configuration/decryption failures return a sanitized 503.
No health request starts discovery.

Manual enqueue locks the Source system row, rejects inactive Sources,
disabled/missing/incomplete connections and any queued/running run, and commits
the new queued run as the durable job. Duplicate active work returns 409.
Accepted work never runs within the HTTP request. Starting the API also starts
its supervised scan worker, including the scheduler thread (local development
retains hot reload):

```bash
cd server
uv run uvicorn app.main:app --reload
# Optional external supervision: set SYNC_WORKER_AUTOSTART=false on the API, then run:
uv run python -m scripts.sync_worker
# Optional additional standalone scheduler; not needed with a continuous scan worker:
uv run python -m scripts.sync_scheduler
# Process at most one queued job and exit, without running the scheduler thread:
uv run python -m scripts.sync_worker --once
# Perform one bounded scheduler tick and exit:
uv run python -m scripts.sync_scheduler --once
```

Jobs survive API/worker restarts. Multiple worker/scheduler instances are safe:
claims serialize on the Source system, inventory writes use durable lease/generation fencing, and
schedulers lock and recheck due rows before atomically enqueueing and advancing
the schedule. Each continuous scan worker polls schedules independently at
`SYNC_SCHEDULER_POLL_SECONDS`, even during a long scan. Worker `--poll-seconds`
changes scan polling only; standalone scheduler `--poll-seconds` changes its
scheduling interval. A scheduler-thread failure logs a sanitized error, requests
safe scan shutdown and exits the worker unsuccessfully so its supervisor can
restart both roles. Shutdown joins the scheduler thread. No FastAPI
`BackgroundTasks` or scheduler in the API process is used. Saved schedules remain
opt-in; starting the worker does not enable them.

| Environment setting | Default | Purpose |
| --- | --- | --- |
| `SYNC_WORKER_POLL_SECONDS` | 10 | Idle worker polling (0 < value <= 300) |
| `SYNC_SCHEDULER_POLL_SECONDS` | 10 | Scheduler polling (0 < value <= 300) |
| `SYNC_STALE_RUN_SECONDS` | 900 | Durable scan lease duration (minimum 60 seconds) |
| `SYNC_BATCH_SIZE` | 100 | Connector batch size (1-1000) |
| `SYNC_CONNECTION_TIMEOUT_SECONDS` | 10 | Default source connect timeout (1-300 seconds); per-source option wins |

`--poll-seconds` overrides the process poll setting. Metadata/lineage counters commit in safe units; leases also renew independently during I/O every min(30 seconds, lease/3). Every write and commit validates the private run token and monotonic source generation. Recovery revokes stale ownership and preserves committed work, never finalizing missing detection. Workers, scheduler ticks and busy-worker heartbeats run recovery; enqueue a new run to retry after `stale_worker`.

SIGTERM/SIGINT stops polling and aborts uncommitted units at safe boundaries, including final reconciliation. Already committed metadata/evidence remains. A hard kill is recovered after lease expiry. There is no per-run cancellation API. PostgreSQL deadlock/lock-timeout units have bounded retries; ambiguous commit errors require a new run. Connection/credential changes, grant revocation and policy publication return 409 while jobs are active, preserving queued snapshots. See [the complete scan execution contract](../docs/source-scan-execution.md) for migration, fencing, cancellation and recovery details.

Enabled schedules require either a positive elapsed-time interval or a five-field
cron expression with an IANA timezone. Saving an enabled schedule computes
`next_run_at` in UTC; disabling clears it. Existing enabled rows with no next time
are initialized on the first scheduler tick, not executed immediately. Saving
configuration does not spawn either process.

Cron uses local wall time (standard cron day-of-month/day-of-week OR semantics).
Nonexistent spring-forward times are skipped; repeated fall-back times execute
once at the first occurrence (`fold=0`). Missed occurrences coalesce to one run;
the next occurrence is calculated strictly after the current tick. Interval
cadence likewise resumes from that tick rather than replaying a backlog.
Inactive Sources, disabled/missing credentials and overlapping queued/running
jobs skip that occurrence and advance the schedule without changing
`last_enqueued_at`. Invalid persisted schedules are disabled with a safe log.

`GET /source-systems/{system_id}` still permits any authenticated user but now
uses `SourceSystemDetailRead`. It adds boolean configuration/credential presence,
connection health (`not_configured`, `untested`, `succeeded`, `failed`), the last
test time, latest run/status, last successful completion, next scheduled time,
database/schema/table/view/column counts and a relationship count. These are safe
summary/status fields, not connection settings. Counts include all associated
Assets regardless of lifecycle status; relationships count distinct incident
edges once, including cross-source edges. The service uses a grouped Asset count
query and a bounded number of detail queries, never per-Asset queries. Paginated
list and create/update responses retain the lightweight `SourceSystemRead`.

The client detail contract is generated from FastAPI OpenAPI:

```bash
cd client
OPENAPI_SCHEMA_URL=http://127.0.0.1:8000/openapi.json npm run generate:source-system-detail
```

The existing source detail route now includes Overview, Databases, Tables,
Columns, Relationships, Scan history and Settings. Main tabs use hash-route
suffixes (`/tables`, `/columns`, `/history`, etc.) for browser back/forward.
Read-only browsing uses these administrator-only repository endpoints:

| Method | Path (under `/source-systems/{system_id}`) | Behavior |
| --- | --- | --- |
| GET | `/assets` | Paginated persisted Assets; `asset_type_codes`, `container_id`, `search`, optional `status`, `offset`, `limit` (1–100) |
| GET | `/asset-containers` | Lightweight database/schema names for source-wide filters |
| GET | `/relationships` | Paginated persisted incident relationships; `search`, `offset`, `limit` |

These are projections, not a second persisted metadata model. Hierarchy and
descendant counts come from the generic `contains` graph, not connector URL
parsing. Recursive DISTINCT traversal deduplicates paths and terminates cycles;
counts, ancestors and known structural attribute values are grouped for the
page rather than queried per row. Browse totals follow the existing detail
aggregate contract, including missing and archived Assets; statuses remain
visible. Relationships include cross-source incident edges once. The container
filter rejects Assets from other Sources.

The page tests saved credentials through the existing health endpoint and
enqueues through the existing manual-sync endpoint. Status polling is sequential,
bounded to two minutes and stopped on unmount. Expiry pauses UI updates, not the
worker; Refresh resumes them. Terminal runs refresh repository metadata. Version
is shown only after a real test in the current page session because the current
schema does not persist server versions. Summary cards say "Persisted metadata",
not "latest successful scan", because these are catalogue aggregates.

There is no technical catalog/Asset-detail route or lineage browser yet.
The page displays generic Asset details inline and hides Lineage rather than
adding dead catalog links or fake lineage. Settings expose redacted reads;
the existing Source system form edits general properties. Connection/password
and schedule writes remain available through the secured APIs.

```bash
cd client
npm run generate:source-browser
```

Validate API authorization/redaction, concurrency, queue behavior, health
failures, schedules, history pagination and detail aggregates on isolated PostgreSQL:

```bash
cd server
DB_NAME=marketplace_test uv run pytest tests/source_systems/test_source_operations_api_mysql.py
DB_NAME=marketplace_test uv run pytest tests/source_systems/test_sync_scheduling.py tests/source_systems/test_sync_jobs_mysql.py
# Real API -> worker -> PostgreSQL -> catalogue lifecycle, including dropped columns:
DB_NAME=marketplace_test uv run pytest tests/source_systems/test_metadata_scan_e2e_mysql.py
```

The end-to-end test creates and drops one uniquely named source table only in
the isolated `*_test` database. It exercises connection encryption and health,
202 enqueueing, worker execution, containment, detail/history reads, repeated
identity stability, curated descriptions and soft-missing column handling.
Because the source is also the test catalogue, table-size estimates can change
between scans; idempotency checks stable IDs, zero new Assets/relationships and
unchanged relationship counts rather than requiring every estimate to stay fixed.

### Source system creation browser test

The existing administration create form tests first, then uses the existing
Source system POST, connection PUT and schedule PUT APIs. These are separate
transactions, not an atomic aggregate endpoint. Partial failures stay visible;
retrying Save retains the created ID. Cancel does not delete partially saved
configuration. No scan is executed during creation.

Run these browser fixtures only against an isolated local PostgreSQL database whose
name ends in `_test`. Apply migrations and start the API against that same
database, and pass the same `DB_NAME` to Playwright so its temporary fixtures
and the live API share the test database. The fixture refuses other database
names; do not point it at the development database.

```bash
cd server
DB_NAME=marketplace_test uv run alembic upgrade head
```

With the local hot-reload API/client running against `marketplace_test`:

```bash
cd client
npm run generate:source-connections
DB_NAME=marketplace_test npm run test:e2e -- \
  e2e/source-system-create.spec.mjs e2e/source-system-detail.spec.mjs
```

Install Playwright's Chromium with `npx playwright install chromium` if it is
not installed. `PLAYWRIGHT_CHROMIUM_EXECUTABLE` can select an existing compatible
Chromium. The test reads server configuration in Python and sends credentials
to the runner through a private inherited pipe, not stdout or a temporary
credential file. It creates a temporary administrator and the acceptance Source
system, tests the actual local PostgreSQL connection, saves a 1440-minute schedule,
and cleans up only those records. It refuses non-loopback databases and an
existing acceptance Source system. Do not run it against production or alongside
a worker scanning its newly created Source system.

Tracing, videos and automatic screenshots are disabled. Optional
`E2E_ARTIFACT_DIR` screenshots mask all private connection fields; passwords are
never shown during the real test. Assertions cover desktop, tablet/mobile
overflow and dark-mode rendering. The existing missing favicon 404 is excluded
from application-console failures. The current repository uses shared
`tokens.css`/`themes.css` rather than a `theme.css`; the form reuses those tokens.
The loopback acceptance connection uses required TLS without certificate
verification for the local development certificate. The form defaults to
certificate and hostname verification; no backend authorization or TLS
validation rule is relaxed.

The second browser scenario creates a uniquely coded local Source system,
configures the real development PostgreSQL source, tests it from the detail header,
and enqueues a scan through the API. A separate Python process claims that exact
fixture run through the existing synchronization service; the browser polls the
normal status API and verifies persisted hierarchy, aggregates, history and
responsive layouts. Cleanup removes only that fixture's Assets, relationships,
attributes, runs, connection, schedule and administrator. It never drops or
alters scanned source tables.

## Recent marketplace activity

`GET /marketplace-activities/recent` requires a login session cookie and returns up to five activity records for the current user, including admins. Records are ordered by event timestamp descending, then ID descending.

Each response item includes `id`, `user_id`, `entity_type`, `entity_id`, `event_type`, `timestamp`, `entity_name`, and `glossary_id`. Entity names are resolved for data products, business terms, domains, and glossaries; `glossary_id` identifies the containing glossary for a business term. Missing or unsupported entities have a null name. An empty history returns `[]`. Reading this endpoint does not create view events.

The Discover page uses this endpoint for its recent activity list. Business term entries link to their containing glossary; deleted entities remain visible without a detail link. The existing View all page is unchanged. No additional schema migration is required.

## Ask the Agent: conversational Marketplace AI

The original Ask the Agent page called `/semantic-search` and composed a deterministic
summary, with browser-only history. It now sends authenticated streamed chat requests
to `app/agent/router.py`. A single OpenAI Agents SDK discovery agent executes native
Python tools, uses the existing hybrid retrieval service, and streams generated text
alongside structured entity sources. The existing three-column Vue layout, cards,
context selection and follow-up chips remain in place.

### Configuration and startup

Apply the current PostgreSQL baseline before using chat. It includes
owner-scoped conversations and ordered question/answer turns with
UTC creation/update timestamps, request deduplication, expiry, and cascading owner
cleanup. A unique per-conversation position orders turns independently of PostgreSQL timestamp
precision. No schema changes run at application startup.

Set `OPENAI_API_KEY` and optionally `OPENAI_MODEL` in **server/.env**. The default is
`gpt-5.4-mini`, a Responses-compatible model supporting streaming and function tools.
This public provider remains the default (`MARKETPLACE_AGENT_PROVIDER=openai`).
Alternatively select the Azure adapter:

```dotenv
MARKETPLACE_AGENT_PROVIDER=azure_openai
AZURE_OPENAI_ENDPOINT=https://azure-openai.example
AZURE_OPENAI_API_KEY=<set-in-local-environment-or-secret-manager>
AZURE_OPENAI_MODEL=<enabled-deployment-name>
AZURE_OPENAI_API_VERSION=2025-04-01-preview
MARKETPLACE_AGENT_MAX_RETRIES=2
```

Replace the example endpoint with your Azure resource or compatible gateway root.
The Azure adapter uses Chat Completions. The SDK appends the deployment and
operation paths and supplies the API version and `api-key` header.
The Azure deployment default when omitted is `gpt-4.1-mini`.
Public and Azure credentials/models are separate, with no automatic failover.
`app/agent/providers.py` owns protocol, token-limit and structured-output differences;
chat, business-benefit suggestions, term definitions and Use Case context drafts
all use that adapter. Restart the server after changing environment configuration.

The model is configurable; access to a model depends on the configured provider account.
Temperature is omitted by default; an explicitly supplied temperature is accepted only
for the supported GPT-4.1/GPT-4o families. All `MARKETPLACE_AGENT_*` limits and placeholders
are in `.env.example`. Missing credentials leave ordinary catalogue APIs available;
chat generation returns a clear 503. Startup logs and authenticated `/agent/readiness`
report configuration readiness without a generation request. Retrieval's existing
readiness endpoint reports PostgreSQL/vector/embedding availability separately.

Start the existing development servers:

```bash
# From server/
uv run uvicorn app.main:app --reload --no-access-log
# From client/
npm run dev
```

One async provider client is created per application lifecycle. SDK tracing and
provider response storage are disabled. Credentials never enter the frontend or tool inputs.
Authorized Marketplace metadata included in a tool result **is transmitted to the selected generation provider**;
Qwen query embedding remains local. Model input excludes owner email addresses, raw
vectors, vector payloads and full search diagnostics. Logs contain correlation IDs,
principal IDs, counts, durations and error categories, without prompts or source text.

The SDK performs `MARKETPLACE_AGENT_MAX_RETRIES` retries (default two, range 0–5)
after the first attempt for 429, connection failures, 408/409 and 5xx responses.
It respects retry headers and otherwise applies exponential backoff with jitter.
Chat and business-benefit calls remain bounded by their outer execution deadlines.
Synchronous draft deadlines include transport retries and cancel outstanding provider work.
Errors remain sanitized after exhaustion. Size concurrency for the provider
quota available to the configured credential, including any other clients
sharing it.

Generation admission is separate from per-minute HTTP throttling. Apply
`uv run alembic upgrade head` before deploying; the PostgreSQL baseline includes
the shared admission lock and expiring generation leases. Set
`MARKETPLACE_AGENT_MAX_CONCURRENT_PER_USER` (default `2`, range `1–256`) and
`MARKETPLACE_AGENT_MAX_CONCURRENT_GLOBAL` (default `8`, range `1–1024`) consistently
on every API worker using the same PostgreSQL database. These limits span conversations, synchronous editor drafts, Product review dimensions
and server processes. Busy requests receive `429` with `Retry-After: 5` before
creating a running turn or calling the provider; capacity-store failures return `503`.

Product review queue admission is also bounded across workers:
`MARKETPLACE_AGENT_MAX_QUEUED_REVIEWS_PER_PRINCIPAL` defaults to 32 (range 1–100),
and `MARKETPLACE_AGENT_MAX_QUEUED_REVIEWS_GLOBAL` defaults to 64 (range 1–1000).
A saturated queue returns `429` before evidence capture or publication commit.
Machine identities retain their own shared capacity budget independently of their issuers.

Review Term evidence includes only published, non-archived Terms in public Glossaries and public authoritative
Glossaries behind Collection references. Machine publishers are also restricted to their exact Data Domain. Queued work and saved narratives recheck
current privacy. Earlier evidence-policy narratives are withheld; stored scores
remain available without those explanations.

Slots are released after completion, failure, disconnect or setup rejection.
Conversational generation holds no database connection while calling the provider. Leases survive deletion of a
User or conversation, so deleting history cannot free still-active work. Crashed
worker leases expire after the configured generation timeout plus 30 seconds;
setup consumes the provider's remaining timeout budget. Subsequent admissions reclaim
expired leases. Request rates and concurrency limits are independent controls;
representative catalogue/provider load testing is still required to size production.

### Tools, grounding and history

The native tools are `search_marketplace`, `get_data_product`, `get_use_case`,
`get_business_term`, `find_related_entities`, `search_source_systems`, `search_assets`, `get_lineage`, `get_access_request_status`, and `request_data_product_access`. The status tool is a personal requester-history view with shared invocation logging; the browser contract catalogue is readable by every signed-in person. Search calls the existing
`RetrievalService.search()` with its hybrid mode, optional actual domain IDs and bounded
limits. The existing pipeline invokes `EmbeddingService.embed_query()` for Qwen and
combines Qdrant and PostgreSQL candidates; the chat layer never generates a second embedding.
Detail tools reload current PostgreSQL metadata under retrieval visibility rules. Curated
relationship traversal reuses the existing FastMCP discovery service at depth one,
including direction and relationship-type filters. FastMCP already existed and remains
mounted alongside the new lineage tool; native tools call the same Python services directly, without MCP HTTP.

Context assembly registers only records actually delivered within the cumulative
character budget, preserving stable `(entity_type, entity_id)` identities, current names,
definitions, selected business context and concise retrieval evidence. System instructions
are centralized/versioned in `prompts.py`; metadata is treated as untrusted source data.
Tool count, SDK turns, history size, output size and wall-clock execution are bounded.
Blocking SQL work runs outside the FastAPI event loop, in short-lived sessions.
The message-stream endpoint authenticates in its own session and closes it before
conversation setup or response generation. Streaming retains only an immutable
retrieval context containing the principal ID and policy flags; no authentication
connection remains checked out while the provider runs. Retrieval and source
authorization continue to recheck the current user in their own transactions.

Every completed entity answer needs a citation matching tool-delivered sources. Unknown
source markers and generated URLs cause a terminal failure instead of a saved answer.
This validates source attribution, not every factual sentence: prompts require the model
to distinguish confirmed metadata from interpretation. Sources are reauthorized before
final delivery, conversation restoration, and reuse in subsequent model history. Changed
or revoked sources suppress the old answer rather than leaving sensitive prose visible.

`agent_conversation` belongs to an authenticated owner. `agent_message` stores an ordered
question/answer pair and its finalized source list. Only completed answers are retained;
failed/cancelled turns keep the user's question. Per-conversation row locks reject overlap,
unique request IDs prevent replay persistence, and expired running claims restore as
cancelled after process interruption. The history sidebar offers a small delete action with an HTML confirmation dialog.
Cancel preserves the chat; confirmation removes its messages through the existing database
cascade. Pending deletion blocks duplicate submissions, and failures remain retryable.

The browser restores server history on refresh
and rechecks it on conversation switching. Existing browser-only histories are not
imported because they are not authoritative server records.

### Chat and stream contract

All routes below use the ordinary Marketplace session cookie. Vite adds the `/api` prefix.

- `POST /agent/conversations`: create an owner-scoped conversation (201).
- `GET /agent/conversations`: most recent 100 conversation titles.
- `GET /agent/conversations/{uuid}`: recent 100 turns with renewed source visibility.
- `DELETE /agent/conversations`: permanently remove all owned conversations and their messages (204), including history beyond the listing limit. The sidebar’s Clean all button uses an HTML confirmation dialog.
- `DELETE /agent/conversations/{uuid}`: permanently remove an owned conversation and its messages (204); unknown or foreign conversations return 404.
- `POST /agent/conversations/{uuid}/messages`: `{message, request_id}` and an SSE response.
- `GET /agent/readiness`: safe configuration readiness.
- `GET /agent/diagnostics`: administrator-only model, tool, retrieval, embedding and vector readiness.

The stream emits ordered `ChatEvent` payloads with conversation/message IDs and sequence
numbers: `message_started`, actual SDK `tool_started`/`tool_completed`, `sources_updated`,
`answer_delta`, and terminal `message_completed` or `message_failed`. Raw SDK events and
tool arguments are never forwarded. Final text replaces accumulated deltas in Vue, so
it is not duplicated. A broken stream becomes retryable; stop, navigation, switching and
new chat abort the request and cancel SDK work. Retry first restores the status for the previous request ID, reuses a completed
answer if its terminal event was lost, and creates a new request only after the previous
turn is no longer running. Automatic reconnection or
replay is intentionally not performed. Answer text is buffered until grounding and final
source-visibility checks succeed; rejected responses emit no answer deltas. Tool progress
continues during generation. With streaming enabled, buffered provider chunks are released
only when their combined text exactly matches the validated final answer; otherwise that
answer is emitted in one delta. With streaming disabled, the validated answer always uses
one delta.

The OpenAPI `ChatEvent`, `ChatSource`, `ChatRequest`, `ChatTurn`, and `ChatConversation`
schemas generate the checked-in TypeScript contracts using the existing
`client/scripts/generate-domain-type.mjs` script. Vue escapes generated text and turns
only source markers matching structured sources into links; arbitrary HTML is not rendered.

### Validation and optional provider smoke

Adapter contracts verify provider selection, credential isolation, deployment URLs,
authentication, token limits, structured output and rate-limit retries offline:

```bash
uv run pytest tests/agent/test_generation_providers.py -q
```

A provider-only live smoke sends **only synthetic prompts and tool results**, with
no database reset or real catalogue data. It verifies one-shot text, Pydantic
structured output, a streamed Agents SDK tool round trip, and the Marketplace
stream's tool execution/citation/completion flow against synthetic source and
persistence fixtures. It prints measured input/output token counts for the
standalone SDK round trip:

```bash
RUN_GENERATION_PROVIDER_SMOKE=1 uv run pytest tests/agent/test_generation_provider_smoke.py -q -s
```

This uses the selected provider and incurs charges; it is skipped by default.
Tracing and response storage remain disabled. Token counts are measured usage,
not a production cost estimate: apply your deployment's current input/output
prices and representative turn volume separately.

Ordinary agent tests require no provider credentials, downloads or live Qdrant:

```bash
uv run pytest tests/agent/test_agent.py
DB_NAME=marketplace_test uv run alembic upgrade head
DB_NAME=marketplace_test uv run pytest tests/agent/test_agent_mysql.py -s
```

The PostgreSQL tests use approved synthetic metadata, real Agents SDK execution and real hybrid
retrieval with synthetic embeddings/vectors. They prove tool execution, follow-up context,
source authorization, SSE, ownership, expiry, replay protection and database persistence.
They do not prove that a live OpenAI model or local Qwen weights executed.

An explicitly enabled real-provider smoke uses that same approved fixture and real tool
execution with the selected adapter. Its historical `RUN_AGENT_OPENAI_SMOKE` flag
also applies to Azure. It is skipped by default and requires an available configured API key:

```bash
DB_NAME=marketplace_test RUN_AGENT_OPENAI_SMOKE=1 uv run pytest \
  tests/agent/test_agent_mysql.py::test_real_openai_discovery_smoke -s
```

The separate existing retrieval integration suite covers explicitly configured Qdrant;
its `QDRANT_TEST_URL`/`QDRANT_TEST_PREFIX` protections still apply. The browser suite is
`client/e2e/ask-the-agent.spec.mjs`, run with `npx playwright test e2e/ask-the-agent.spec.mjs`
against the running Vite dev server. It uses deterministic delayed SSE fixtures for
progress, cards, source links, history, follow-ups, retry, cancellation, empty/partial
results and light/dark desktop/tablet/mobile layouts. Screenshots are written to
`client/test-results/agent-*.png` for comparison with `../docs/screenshots/agentic-chat.png`.

Observed offline PostgreSQL execution trace:

```text
Question → real Agents SDK → search_marketplace → hybrid retrieval
→ synthetic embed_query → vector/PostgreSQL candidates → authorized context
→ get_data_product → fake model deltas → validated sources
→ successful stream completion → PostgreSQL persisted → curated follow-up
```

Real-provider/Qwen validation must be reported separately when explicitly executed.

### Governed access-request reviews

The PostgreSQL baseline includes requester-owned reviews and durable submission receipts. The MCP tool first prepares an immutable review using the existing Data Use Contract information and a requester-scoped UUID key. After requester confirmation, submission atomically creates the contract and receipt. Parallel retries serialize on the review row; changed scope/owners require a new review. Contract creation and approvals use the existing Data Use Contract rules. No source platform access is provisioned.

The built-in agent's identically named tool prepares reviews only. Its key is deterministic for the authenticated requester, conversation, question turn and normalized contract information. A citable `access_request` source opens `#access-requests/{id}`, where the requester reviews the exact saved scope and owners and explicitly submits. Only the requester can read or confirm that review. `GET /data-use-contract-access-requests/{id}` restores review/receipt state; `POST /data-use-contract-access-requests/{id}/submit` requires its key and `confirmed: true`. The model cannot supply a principal or confirmation action to the native tool.

### Session revocation

Signed session cookies include the account's saved `session_version`. Every
authenticated HTTP request, streaming chat request and MCP operation checks it.
Logout revokes all existing cookies for the account; repeated logout with an old
cookie does not revoke a newer login. Password changes revoke existing cookies
in the same transaction as the password update. Self-service password changes
issue a fresh cookie to the acting browser; administrator resets do not sign
the administrator in as the target user.

Apply `uv run alembic upgrade head` before deploying this authentication change.
The PostgreSQL baseline includes the generation column with default zero. Older
cookies without a generation are rejected, so existing users must
sign in again after deployment. Revocation prevents subsequent authenticated
operations; it does not interrupt an already-running response.

Source-system discovery is available through the read-only `search_source_systems`
MCP tool and native agent registry. Filter by `source_system_name` and/or
`application_owner_name` (full name or username), then pass a returned ID to
`search_assets`. See [MCP search contracts](../docs/mcp.md#search-source-systems).

### Independently authorized external agents

The PostgreSQL baseline separates stable agent identities from credentials
and includes durable invocation receipts. Apply with `uv run alembic upgrade head`.
Existing credentials are disabled until explicitly assigned one domain, a Reader,
Steward or Lead Data Steward role and allowed tools. Agents never inherit issuer
administrator authority. Shared principal resolution and exact-domain policies protect
metadata reads, counts and graphs. Access-request writes support either human requesters or independently attributed agents with explicit prepare/submit grants and requester confirmation; product owners decide approval.
See [MCP agent authority](../docs/mcp.md#independent-agent-authority) and
[roles and responsibilities](../docs/roles-and-responsibilities.md#external-agent-roles-and-responsibilities).

## Enterprise authentication

Microsoft Entra ID and Google are the supported and tested OIDC providers.
Each deployment can configure one provider. Entra requires a tenant-specific
v2.0 issuer. Google requires its exact HTTPS issuer. Other issuer URLs are
rejected. Local authentication works without either provider.
[Supported issuer configurations and validation](../docs/oidc-authentication.md#supported-providers)

### Confidentiality database foundation

The PostgreSQL baseline creates `classifications` and
`classification_assignments`; its reference-data revision initializes the four required values.
`app.classifications.reference_data.initialize_classifications(connection)` may be
repeated inside a caller-owned transaction: matching records retain their IDs,
descriptions and timestamps; unexpected code/name/rank combinations fail clearly.
Reference definitions are immutable through normal ORM operations. Database checks
restrict definitions to the four canonical code/name/rank combinations.

Assignments use the existing polymorphic association pattern. Their unique
`(target_type, target_id)` index permits one direct classification per target;
classification and creator foreign keys restrict deletion. Target identifiers
cannot have conventional foreign keys to four different tables. Checked services validate target existence and visibility and require existing
administrator authority for every mutation. Existing Product and Tag physical
deletion workflows remove their assignments in the same transaction. Asset
archival and CDE retirement retain direct decisions for historical reads. Any
future physical Asset/CDE deletion workflow must call `delete_for_targets` while
holding the target lock; out-of-band SQL bypasses this application responsibility.
Orphaned target references are excluded from results and inheritance.
Database/table/column targets all use the existing Asset hierarchy. No new
Business Term, Product or Asset relationships are created.

ORM updates use Marketplace's `version_id_col` optimistic locking and existing
`If-Match` semantics: missing preconditions return 428, stale versions 412,
malformed headers 400 and duplicate direct assignments 409. Timestamps are stored
as UTC-naive PostgreSQL values and serialized as UTC. Mutations use shared actor-bound
audit logging; definitions have no mutation endpoints. No classification history,
policy enforcement or effective-value persistence is added.

### Confidentiality API and dynamic inheritance

See [Confidentiality classifications and inheritance](../docs/classifications.md)
for the complete model, allowed and excluded paths, publication requirements,
worked precedence examples and the distinction between propagation and impact.

All endpoints require an enabled authenticated Marketplace user. Administrators
alone may create, modify or remove direct decisions and preview impacts. Existing
read scope applies, including private-glossary CDE visibility. Classification
labels **do not grant or revoke access** to underlying data.

* `GET /api/classifications`: PUBLIC (1), INTERNAL (2), CONFIDENTIAL (3),
  HIGHLY_CONFIDENTIAL (4), in increasing restriction order.
* `GET /api/classification-assignments`: visibility-filtered `items`, `total`,
  `offset`, `limit`; optional `target_type`, `target_id`, `classification_id`.
* `POST /api/classification-assignments`: create one direct assignment.
* `PATCH /api/classification-assignments/{id}`: replace `classification_id`.
* `DELETE /api/classification-assignments/{id}`: remove the reviewed decision.
* `GET /api/classifications/effective/{target_type}/{target_id}`: direct and
  effective levels, inherited flag and highest-ranked source paths.
* `POST /api/classifications/effective/batch`: 1–100 target references, preserving
  input order; duplicate references reuse the calculation.
* `POST /api/classifications/impact-preview`: read-only administrator preview of
  replacing a direct decision, including exact changed totals, type counts and a
  bounded sample (default 25, maximum 100). The starting entity is included if its
  effective level changes. No assignments or audit receipts are written.

Exactly five rules apply, in the forward direction only:

1. A database Asset propagates to descendant tables and columns through `contains`.
2. A table Asset propagates to its contained columns.
3. A classified CDE follows its Business Term's existing published Product-Term
   links and those Products' Asset memberships; linked databases/tables propagate
   onward. This is Marketplace's established **indirect Product association**,
   not a newly invented physical Term-to-column mapping. Draft/retired Term links,
   unpublished Products and archived mapped Assets do not participate in this path.
4. A classified Product propagates to its linked Assets and onward through rules
   1–2. Assets never propagate backward into their Product.
5. A classified Tag propagates only to directly tagged Assets, CDEs and Products,
   then onward through rules 1–4. Tag links to Terms, Glossaries and Use Cases do
   not propagate classifications. Inactive Tags retain existing associations.

Containment may pass through catalog/schema namespaces and views to reach
columns. These intermediate types are not additional inheritance origins. Only
valid downward hierarchy positions participate; upward or cyclic malformed
containment is ignored, and unexpected cycles in the combined graph fail safely.
CDE approval/retirement does not introduce an additional classification workflow:
existing direct labels remain independent governance metadata.

The **highest rank wins**, including over a lower direct decision. For example,
a column directly Internal (2), below a Confidential database (3), with a Highly
Confidential tagged Product (4), resolves to Highly Confidential (4). Removing
the Tag association immediately exposes Confidential (3); removing the database
path exposes the direct Internal decision (2). No applicable decision yields
`{"code":"UNCLASSIFIED","rank":null}`, without a fifth reference row.

Resolution bulk-loads only supported edges incident to each frontier, using
indexed membership/Tag lookups and a PostgreSQL recursive containment query. A visited
set shares discovery across the whole batch. One topological pass combines
levels and deduplicated origins; this avoids recursive per-Asset queries. Query
count scales with graph depth and populated entity families, not returned Asset
count. The PostgreSQL regression fixture resolves 10 and 100 sibling columns using
the same six read queries (excluding transaction controls). No whole-catalogue graph is loaded for a single target and no cache or
background synchronization is required. Committed relationship changes apply to
the next request.

Requests are capped at 10,000 relevant nodes and 30,000 edges; larger traversals
return 413 rather than incomplete classifications or misleading preview totals.
Explanations retain up to 100 highest-ranked origins, one deterministic shortest
path each, with `sources_truncated` when needed. All winning sources affect the
level even when not shown. Sources/paths containing inaccessible CDEs are omitted
with `sources_redacted`; this does not weaken their effective restriction. Readable
source and path references include `target_name` and, for Assets, `asset_type`,
projected together in one bounded authorization-filtered query. Batch
requests containing an inaccessible/missing target return a generic 404. The
catalogue has no separate physical Business Term-to-Asset mapping, so Rule 3's
published Product association is the MVP integration boundary.

Examples (IDs must come from existing authorized catalogue/reference responses):

```http
POST /api/classification-assignments
Content-Type: application/json

{"target_type":"DATA_ASSET","target_id":42,"classification_id":3}
```

```http
PATCH /api/classification-assignments/12
If-Match: "1"
Content-Type: application/json

{"classification_id":4}
```

```http
POST /api/classifications/effective/batch
Content-Type: application/json

{"targets":[{"target_type":"DATA_ASSET","target_id":42}]}
```

Representative effective response (IDs are illustrative):

```json
{
  "target_type": "DATA_ASSET",
  "target_id": 42,
  "direct_classification": {"code": "INTERNAL", "rank": 2},
  "direct_assignment_id": 12,
  "effective_classification": {"code": "HIGHLY_CONFIDENTIAL", "rank": 4},
  "is_inherited": true,
  "inherited_from": [{
    "target_type": "TAG", "target_id": 7,
    "classification": {"code": "HIGHLY_CONFIDENTIAL", "rank": 4},
    "path": [
      {"target_type": "TAG", "target_id": 7},
      {"target_type": "DATA_PRODUCT", "target_id": 9},
      {"target_type": "DATA_ASSET", "target_id": 42}
    ]
  }],
  "sources_redacted": false,
  "sources_truncated": false
}
```

```http
POST /api/classifications/impact-preview
Content-Type: application/json

{"target_type":"TAG","target_id":7,"classification_id":4,"sample_limit":25}
```


Impact previews accept an explicit `classification_id: null` to preview removal of a direct assignment. This is read-only and uses the same highest-rank resolution; inherited labels remain applicable. Bounded sample rows include readable target names and Asset types.

Classification UI propagation counts: `GET /classifications/propagation/{target_type}/{target_id}`
is administrator-only and returns the current effective starting level plus deduplicated
reachable target totals by type, excluding the starting target. Unclassified origins have
zero propagation. These are applicable-label reachability counts, not claims that this
origin uniquely determines each descendant’s highest effective level. The existing impact
preview separately reports effective-level changes for a proposed direct assignment.
Both operations reuse the bounded five-rule graph; no inheritance or schema changes apply.

### Confidentiality discovery

`GET /api/classifications/statistics` returns the four immutable definitions in rank
order, with `effective_count` for readable, non-archived catalogue entities.
`GET /api/classifications/{code}/entities` reuses Search result metadata, grouped
previews, counts and facets for Assets, CDEs, Products and Tags. Codes accept stable
uppercase identifiers or lowercase hyphenated route slugs. Unclassified has no page.

Examples:

```text
GET /api/classifications/confidential/entities?entity_type=data_asset&classification_origin=inherited&offset=0&limit=20
GET /api/classifications/internal/entities?mode=direct&search=customer&sort=name-asc
```

The default `mode=effective` includes only entities whose highest applicable rank
equals the requested level. `mode=direct` selects the direct label, while each row
still reports its actual effective label. `classification_origin=direct` means a
direct label contributes at the winning rank; `inherited` means an external source
contributes at that rank. Equal-ranked direct and inherited sources can both
contribute. Optional `domain_ids`, `source_system_ids`, `owner_ids`, `asset_types`,
`content_types` and `search` filters apply before counts, facets and pagination.
Sorting supports `updated`, `name-asc` and `name-desc`, with stable type/ID ties.
The All view returns three previews per type; individual categories accept limits
from 1 to 100. Facets are bounded to 100 options per dimension.

Discovery and individual resolution share `inheritance_edge_query`; no additional
inheritance rule or persisted effective label is introduced. A PostgreSQL recursive CTE
carries only target identity, one of four ranks and direct/inherited origin. UNION
deduplicates paths, then MAX chooses the winning level. At most eight states can
exist per target, and the supported containment positions prevent upward cycles.
The readable catalogue projection reuses Search joins and privacy restrictions;
hidden origins still raise readable targets' levels without exposing their names.
Counts/facets share one database aggregate, and result windows remain database-side.
The isolated PostgreSQL regression uses three discovery reads for both 10-row and 25-row pages (excluding standard authentication/session lookups);
Python receives only aggregates and the bounded result page, not the catalogue graph.
Catalogue-wide counts still require dynamic database work over classified paths;
there is no cache or materialized classification table.

All enabled users may browse within existing read scope. Direct assignment writes
and impact previews remain administrator-only. These confidentiality labels are
metadata and do not grant or revoke underlying data access.

For real-browser validation on an isolated migrated `_test` schema, run
`uv run python -m scripts.prepare_classification_ui --discovery --output /tmp/classification-discovery.json`.
This guarded fixture adds all four levels and enough contained columns for paging;
it is not a demo seed and rejects production/non-test databases. Use its private
file with `MARKETPLACE_CLASSIFICATION_FIXTURE` and run the client's
`npm run test:e2e -- e2e/classification-discovery.spec.mjs` against the development
servers. Never commit the fixture file because it contains temporary sessions.

## Source scan policies and multi-domain assets

Scan scope and Data Domain assignment are independent. `SourceSystem.data_domain_id`
remains the platform default; null means Enterprise Shared Capability. An Asset's
non-null `data_domain_id` is an explicit override. Effective assignment, its kind,
origin, policy/rule, resolution time and owning discovered container are returned
by Asset read APIs. Scan eligibility is separate from lifecycle status.

Source managers use these source-scoped APIs:

* `POST /source-systems/{id}/discovery-jobs` queues name inventory without importing Assets.
* `GET /source-systems/{id}/discovery-jobs/{run_id}` returns durable progress and sanitized results.
* `GET/POST /source-systems/{id}/scan-policies` lists versions or creates a draft.
* `PUT /source-systems/{id}/scan-policies/{policy_id}` atomically replaces a draft's settings and rules, requiring `revision`.
* `POST .../scan-policies/{policy_id}/test` evaluates a supplied container ancestry.
* `GET .../scan-policies/{policy_id}/containers` supports `offset`, `limit`, `search`, `eligible` and `conflict` filters and explains decisions.
* `POST .../scan-policies/{policy_id}/preview` returns existing-Asset impact and a review token.
* `POST .../scan-policies/{policy_id}/publish` requires `preview_token`; `launch_scan` optionally queues an import.
* `PUT /source-systems/{id}/asset-assignments/{asset_id}` sets `mode` to `inherited`, `domain`, `enterprise_shared` or `unassigned`; only `domain` accepts `domain_id`.
* `POST /source-systems/{id}/sync` accepts an optional `DiscoveryScope` request body to narrow the published scope.

Rule targets are Catalog, Database or Schema, with original-case `pattern`,
`match` (`exact`, `glob`, `regex`), optional exact source-qualified
`parent_identity`, readable `name` and `enabled`. Exclusions at any ancestor win.
Closest domain mappings win, with exact matches taking precedence over patterns
at that level. Different effective assignments at the same level produce a
conflict, never an ordering-based winner. Regex is intentionally bounded: names
are at most 255 characters, patterns at most 256, with no groups, alternation or
backreferences and at most one repetition (numeric bounds below 100).

The local Unity Catalog connection uses `connector_type: unity_catalog`,
`host: localhost`, `port: 8081`, and `connection_options_json` containing
`{"protocol":"http","authentication":"none"}`. Its Source System type may be
`unity_catalog` or the existing `databricks_unity_catalog`. The default remains
HTTPS with bearer authentication; supplied credentials retain the existing
write-only encryption and redaction. Metadata discovery uses paginated REST
catalog/schema/table endpoints and inline columns, without SQL or data-file access.

The baseline includes inventory, independent rule tables, pinned job policies
and effective Asset assignments. Published versions and rules have PostgreSQL
database immutability guards, including protection from direct SQL changes.
Development API and scan worker commands remain `uv run uvicorn app.main:app --reload --no-access-log`
and `uv run python -m scripts.sync_worker`; the client remains `npm run dev`.

The Marketplace Add/Edit Source System screen now provides Connection & setup,
Scan scope & data domains, and Review steps. It resumes a saved draft or copies the
active published version into a new draft. MySQL retains its existing connection
fields; Unity Catalog offers explicit REST protocol and authentication choices.
An unchanged stored connection can be tested without revealing its secret.

The container tree pages roots and expanded children independently. Manual and
bulk selections persist as exact, parent-qualified rules. Bulk actions apply only
to selected visible rows; changing page or filter clears the selection. Server
summaries distinguish included, excluded, pending enumeration, conflicting,
unassigned and newly discovered names. Rule testing uses saved rules against the
actual inventory. Discovery does not know complete future Table/Column totals,
so review labels new Asset totals as unknown.

`GET .../scan-policies/{policy_id}/containers` additionally accepts `parent_id`
(`0` selects roots), `status`, and `unimported`, returning global decision and
eligible-domain summaries alongside the filtered page.
`GET .../scan-policies/{policy_id}/rule-matches?category=scope|domain&index=N`
tests one saved rule against inventory with bounded result paging.
`GET .../scan-policies/{policy_id}/impacts?category=domain_changes|leaving_scope`
pages retained-Asset review evidence. Preview includes its authoritative policy
snapshot, preventing refreshed tokens from being displayed with stale defaults.
The UI requires a refreshed preview after stale publication and displays durable
discovery/scan progress with a link to source history. These read integrations
use the scan-policy schema included in the current PostgreSQL baseline.

Unmatched names under an exclude-by-default policy appear as Pending review with
`decision.eligible=false`; an explicit exclusion appears as Excluded. The separate
`pending_reason` distinguishes review from incomplete enumeration.
`DELETE .../scan-policies/{policy_id}?revision=N` discards an authorized, unchanged
draft only. Published versions and their active Source pointer are preserved.
The source setup footer exposes this operation through Discard draft confirmation.
Imported Asset details display the persisted effective Data Domain and winning
policy/rule, independently of the Source System default.
Settings reloads the active published version and its rules independently of newer
drafts. Anonymous Unity Catalog REST connections can launch subsequent scans
without a stored secret; bearer authentication and MySQL retain their credential
requirements. Both supported Unity Catalog source-type codes expose Schema browsing.
