# Operations Runbook

[Marketplace guide](README.md) → Operations Runbook

This runbook is for application operators supporting the marketplace. It connects the consumer-facing symptoms with the API, database, metadata workers and semantic services that support them. Infrastructure access is separate from the application's Guest and Administrator roles.

The commands below use an already configured development environment. Follow the repository's [setup instructions](installation.md) for dependencies, local environment configuration and database preparation. Run production processes through the deployment's approved supervisor and settings; these examples do not define a production hosting platform.

For hosted installations, follow the [deployment guide](deployment.md) and your
operator's infrastructure runbook for health checks, logs and network access.
Verify connectivity from the intended client network before disabling public
access.

## Know which service owns the work

| Component                          | Responsibility                                                           | Typical symptom when unavailable                           |
| ---------------------------------- | ------------------------------------------------------------------------ | ---------------------------------------------------------- |
| Vue development server             | Serve the local interface and forward browser API calls.                 | Local page fails to load or cannot reach `/api`.           |
| FastAPI application                | Authenticate users and serve catalogue, contract, chat and MCP requests. | Requests fail across otherwise unrelated pages.            |
| PostgreSQL                         | Store authoritative records and durable jobs.                            | Reads, saves and queue operations fail.                    |
| Metadata worker                    | Execute queued Source System discovery.                                  | Scan requests remain queued.                               |
| Metadata scheduler                 | Enqueue due scheduled scans.                                             | Manual scans work but scheduled work does not appear.      |
| Semantic indexing worker           | Refresh eligible derived representations and vectors.                    | Metadata is current but semantic answers lag.              |
| Local embedding runtime and Qdrant | Produce and retrieve compatible semantic representations.                | Semantic health or retrieval reports a dependency failure. |
| Configured generation provider     | Generate grounded agent responses using its allowed tools.               | Chat fails even though ordinary catalogue reads work.      |

By default, the API supervises a metadata worker (with its own scheduler thread) and one AI mapping worker serving all three mapping queues. These need no separate startup commands. Deployments can opt out with `SYNC_WORKER_AUTOSTART=false` and `AI_MAPPING_WORKER_AUTOSTART=false`. After you configure a model and Qdrant and set `SEMANTIC_INDEXING_ENABLED=true`, the API also runs the existing semantic worker in-process: drain queued changes at startup, then poll hourly while idle. It shares the API embedding runtime, but still requires a provisioned active model and compatible Qdrant collection. Set `SEMANTIC_BACKGROUND_ENABLED=false` for external indexing supervision; `SEMANTIC_BACKGROUND_INTERVAL_SECONDS` controls the default 3,600-second interval. **Settings → Semantic services → Start indexing** retries background startup, or launches the standalone worker in external mode. The Qwen indicator reports configured local model files; API model allocation is shown separately. See [semantic service administration](semantic-indexing.md#administrator-settings) for heartbeat interpretation and process ownership. Enabling a feature setting does not prove its supporting service is healthy.

## Start local application services

From `server/`, start the development API:

```bash
uv run --no-sync uvicorn app.main:app --reload --no-access-log --host 127.0.0.1 --port 8000
```

In a separate terminal, from `client/`:

```bash
npm run dev
```

The default local interface is `http://localhost:8080`. FastAPI's API reference is at `http://localhost:8000/docs`; the client forwards `/api` calls to the API. Check the actual configured host and port if these differ in your environment.

Use the configured PostgreSQL database and current migrations. From `server/`, `uv run --no-sync alembic current` inspects the database revision. Applying migrations, restoring backups and seeding data are separate controlled operations; do not use a reset or test-data command to repair a live application database. Refer to the [migration procedure](installation.md#database-migrations-and-demo-data).

## Recover a local account password

An operator with access to the server environment and its configured database can
reset an existing local account password without signing in to the application.
From `server/`, run:

```bash
uv run --no-sync python -m scripts.reset_password USERNAME
```

Replace `USERNAME` with the account username, then enter and confirm the new
password at the hidden prompts. Run from an interactive terminal. Password
arguments are rejected to keep credentials out of process listings and shell
history; the command also refuses input when terminal echo cannot be disabled.

The command uses the normal backend configuration (including `server/.env` and
environment overrides). Confirm that this configuration targets the intended
database before running it. The API need not be running. New passwords must have
12–128 characters, including an uppercase letter, a lowercase letter, a digit and
a symbol; spaces do not count as symbols.

A successful reset saves only a password hash and revokes all existing sessions
for that account. It does not create an account, change its role, or re-enable a
disabled account. Missing, disabled and SSO-managed accounts are rejected with a
nonzero exit status. Reset SSO credentials at the identity provider instead.
Local sign-in must also be enabled by the deployment's authentication mode.

## Operate OpenID Connect sign-in

Read [OpenID Connect and Single Sign-On](oidc-authentication.md) for the complete settings and provider-registration guidance. The backend validates authentication settings at startup. Configure one supported provider: a tenant-specific Microsoft Entra v2.0 issuer or the exact Google issuer. The generic Entra `common` and `organizations` issuers are not accepted.

| Mode     | Required policy                                                                 |
| -------- | ------------------------------------------------------------------------------- |
| `local`  | `OIDC_ENABLED=false`; no provider configuration needed.                         |
| `oidc`   | `OIDC_ENABLED=true`; disable local password sign-in and registration.           |
| `hybrid` | `OIDC_ENABLED=true`; allow local accounts and the configured external provider. |

Before enabling OIDC, review the additive migrations `0053_oidc_identity` and `0054_google_oidc_subject` and apply the complete current migration chain through the normal deployment workflow. Do not reset or seed the database to enable authentication. Keep client secrets and the shared encryption key in backend configuration, outside Vite variables and public files.

Register the exact configured callback with the provider. The normal local example uses `http://localhost:8000/api/auth/oidc/callback` and frontend root `http://localhost:8080/`; a deployment can use another explicitly registered supported callback. Use the same scheme and hostname for callback and frontend, with ports allowed to differ for local development. Avoid mixing `localhost` and `127.0.0.1`. Public deployments require HTTPS and `SESSION_COOKIE_SECURE=true`.

Inspect `GET /auth/providers` on the API, or `/api/auth/providers` through the browser proxy. The response contains only `local`, `microsoft` and `google` availability booleans. Check these before assuming a missing button is a client rendering defect. Do not toggle the mode just to bypass a provider configuration error.

`OIDC_AUTO_PROVISION` defaults to false. Enable it only under the intended onboarding policy; newly created users receive Guest. `OIDC_SYNC_USER_PROFILE` defaults to false. Set it to true to refresh available names and email on later sign-ins. First-time provisioning records the provider profile and derives a local username from its email. There is no group-to-role mapping or automatic email-based account linking. A valid provider login does not reactivate a disabled user.

All API processes handling the same sign-in flow need the shared database and encryption key. The flow is encrypted, browser-bound, single-use and expires after ten minutes. Restart a failed attempt from the login page rather than replaying a callback. Browser writes also enforce origin checks; cookie-based non-browser writes without an Origin require `X-Marketplace-CSRF: 1`. The shared client sends the header. Use the configured same-origin proxy; cross-origin CORS is not enabled.

Set `ENV=PRODUCTION` to enforce OIDC callback suppression in the API's Uvicorn access logger. `ENV=DEVELOPMENT` is the default and retains development access logging. Sanitized callback failure categories remain available. Configure reverse proxies and external request collectors separately to omit callback query strings so temporary authorisation codes are not retained. An available sign-in button, successful provider metadata or a redirect to a provider does not establish that live code exchange, provisioning and return navigation work. Verify an authorised end-to-end user login, repeat login identity, current permissions and sign-out before reporting a deployment as verified.

For sign-in problems, inspect mode/flag agreement, provider availability, exact registered callback, TLS, shared flow storage, provisioning policy and suspension. Preserve the generic user-facing error boundary; do not log provider token responses or full callback URLs. Marketplace sign-out revokes the account's sessions and deliberately leaves provider sessions active.

## Operate metadata discovery

Normal API startup supervises the scan worker, which runs scheduling in a
background thread. No separate scheduler terminal is required. If the deployment
sets `SYNC_WORKER_AUTOSTART=false`, run the combined worker under its process
manager from `server/`:

```bash
uv run --no-sync python -m scripts.sync_worker
```

An optional standalone scheduler is still available with
`uv run --no-sync python -m scripts.sync_scheduler`. Both commands support
`--once` for one bounded processing cycle and `--poll-seconds` to override their
foreground polling interval. Worker `--once` does not start scheduling. A worker
cycle may execute a queued scan; it is not a read-only health check. The embedded
scheduler uses `SYNC_SCHEDULER_POLL_SECONDS` and keeps polling during scans.
Scheduler-thread failure stops the combined worker with an error so supervision
can restart it; shutdown waits for both roles at their safe boundaries.

Before retrying a queued or failed scan, review the Source System's active state, configured connection, connection enablement, credentials, last explicit connection test and scan history. A connection test updates recorded health without discovering Assets. Scan enqueueing returns before execution completes.

Default operational settings include a two-second worker poll, five-second scheduler poll, 900-second stale-run threshold, batch size 100 and ten-second default connection timeout. Refer to the [source operations settings](../server/README.md#source-system-operations-api) for bounds and per-source behaviour.

Durable jobs survive process restarts. Source locks prevent overlapping scans. Expired heartbeats fail stale runs without automatic replay or missing-object reconciliation. Diagnose the cause and enqueue a new run when appropriate. A still-live stale worker can retain its execution lock until it exits; a stale status does not by itself prove the remote operation stopped.

A graceful interrupt lets an active batch finish and records cancellation at a batch boundary, without missing detection. Allow sufficient shutdown time for a source timeout and a batch. There is no per-run cancellation API.

Scheduled work depends on saved enabled schedules and a running continuous scan worker (or optional standalone scheduler). Check the timezone and next-run time. A scheduled configuration does not spawn a process, and the absence of a standalone scheduler process is not a failure when scheduling runs inside the worker. Review scheduler-role startup/poll/failure logs as well as actual successful scope and diagnostics before treating a source as refreshed. See [Source Systems](source-systems.md).

## Inspect semantic indexing

From `server/`, inspect queued and completed states:

```bash
uv run --no-sync python -m app.semantic_index.indexing.cli status
```

Check the configured prerequisites before running an enabled worker:

```bash
SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.cli health
```

The health command checks prerequisites rather than performing inference. It does not establish that a real user query or a model response will succeed. The pinned local model artifact, active registry selection, embedding settings and vector collection must agree.

Normal enabled API startup includes hourly background indexing. For independent
supervision, set `SEMANTIC_BACKGROUND_ENABLED=false` on the API and run:

```bash
SEMANTIC_INDEXING_ENABLED=true uv run --no-sync python -m app.semantic_index.indexing.worker
```

A worker does not download a missing artifact during startup. Model acquisition and vector collection provisioning are explicit setup steps described in the [backend semantic indexing reference](../server/README.md#durable-semantic-indexing-worker) and [Semantic Indexing and Retrieval](semantic-indexing.md). Do not switch model revisions without planning compatible collection provisioning and reindexing.

Preview broad indexing or failed-job retries before enqueueing them:

```bash
uv run --no-sync python -m app.semantic_index.indexing.cli reindex-all --page-size 100 --dry-run
```

```bash
uv run --no-sync python -m app.semantic_index.indexing.cli retry-failed --limit 100 --dry-run
```

Removing `--dry-run` changes the queue. Use that only after reviewing the scope and diagnosing failures. Queueing a refresh does not execute inference immediately. Unsupported or ineligible catalogue content will not become semantically discoverable simply through repeated reindexing.

## Diagnose chat and MCP separately

First confirm the user can sign in and read the relevant catalogue record. Then inspect the configured generation provider, semantic prerequisites and request or worker logs. Distinguish generation failures, retrieval dependency failures and a valid search with no eligible results.

The built-in agent uses native application tools and its own grounding flow. [MCP](mcp.md) is a separate Streamable HTTP interface over catalogue services. Its keyword search does not use the semantic retrieval path. Check advertised tools and an authenticated read separately; an empty MCP resource listing is expected.

Conversation history belongs to the signed-in conversation owner. Operators should use safe diagnostic identifiers and service state, rather than copying session credentials or private conversation content into general logs or support tickets.

## Handle an incident

1. Establish the affected users, action, time and catalogue references.
2. Check API and database availability before investigating a specialised worker.
3. Inspect the saved business outcome: a failed response can follow a successful save.
4. For asynchronous work, inspect queue state, heartbeat, worker logs and dependency readiness.
5. Resolve the cause before retrying; preserve current catalogue data and completed decisions.
6. Verify the affected workflow with the permitted account and report the observed result.

Logs can contain correlation identifiers, tool names, principal IDs, timings, safe error categories and counts. Keep secrets out of diagnostics. Do not infer complete lineage, successful source reconciliation or valid model ranking from a process merely being alive.

For user-facing first checks, see [Troubleshooting](troubleshooting.md). Technical references include the [backend README](../server/README.md), [metadata worker](../server/scripts/sync_worker.py), [scheduler](../server/scripts/sync_scheduler.py) and [semantic CLI](../server/app/semantic_index/indexing/cli.py).

## Inspect domain statistics

Administrators can open **Settings → Domain statistics** from the profile menu. The overview shows totals and direct inventory for every domain, including empty domains and all lifecycle states. Use **Refresh statistics** to request a new snapshot; a failed refresh keeps the previous counts with an explicit stale-data message.

`GET /admin/domain-statistics` requires an administrator browser session and returns `checked_at`, `totals`, and `domains`. Users are distinct domain owners and responsibility holders; the overall total deduplicates people across domains and excludes unassigned accounts. Business Terms count current identities (including archived terms), without revision history. Contracts belong to the Use Case’s domain. Nested domain inventories remain separate rather than rolling into parent counts. This is a read-only aggregation over existing tables; no schema migration or background worker is required.
