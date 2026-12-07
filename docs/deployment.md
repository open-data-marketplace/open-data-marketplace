# Deployment

[Documentation index](README.md) · [Project overview](../README.md)

For the single-host container reference, see [Linux Docker deployment](docker-deployment.md).

Prepare dependencies, environment settings and migrations with [the installation guide](installation.md). For ongoing operations, see the [Operations Runbook](operations-runbook.md).

For hosted deployments, validate PostgreSQL connectivity and certificate
verification, separate runtime and migration roles, and run migrations as a
release step before starting the API. See [production setup](#production-setup).
For a private deployment, verify DNS and connectivity before disabling public
network access.

Use local accounts or select one supported OIDC provider. Marketplace supports
tenant-specific Microsoft Entra ID and Google. Register the exact production
HTTPS callback for your deployment. [Provider configuration](oidc-authentication.md#supported-providers)

## Production setup

Before exposing the application to an untrusted network, review endpoint authorization and configure HTTPS, secrets and network access for your environment.

For a secured deployment:

- Install server dependencies with `uv sync --locked --no-dev`; configure `.env` and run migrations before starting the API.
- Set `ENV=PRODUCTION` and `SESSION_COOKIE_SECURE=true` in the server environment for HTTPS. Startup refuses production configuration with missing or disabled secure cookies, including local password authentication. Use a stable, private `ENCRYPTION_KEY` across API processes. In every environment, a missing or malformed key stops startup with configuration guidance before database checks or application services start. Restore the original key for an existing installation; generate a key only for a new installation using the [installation instructions](installation.md#server-setup). The default `ENV=DEVELOPMENT` continues to support local HTTP.
- In production, set a TCP `DB_HOST` that matches the PostgreSQL server certificate, `PGSSLMODE=verify-full`, and `PGSSLROOTCERT` to an absolute path to the approved PEM CA bundle. Apply these settings to the API, every worker, and the Alembic migration job. Production startup rejects missing or invalid TLS settings. Development and test use libpq's configured behavior.
- Select and set both [catalogue access and local registration](#public-discovery-and-private-entry) explicitly in the production environment. Use private discovery and close self-registration for internal installations.
- Run `uv run --no-sync uvicorn app.main:app --no-access-log --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1` under a process manager, without `--reload`. This explicitly trusts forwarded client addresses only from the local Nginx proxy.
- Build the client with `cd client && npm ci && npm run build` from the repository root **before starting the server**. FastAPI serves `client/dist/` at `/`, including JavaScript and CSS under `/static/`. The build uses `/static/` to avoid the existing `/assets` API routes. Do not use Vite's development server in production.
- The built client calls `/api/*`, which FastAPI now handles directly. Existing unprefixed API routes and `/docs` remain available. Hash navigation (for example `/#domains`) works on refresh; unknown files and API routes return 404 rather than the application HTML.
- The build directory defaults to the repository's `client/dist`, independent of the working directory. For separate packaging, set `CLIENT_DIST_DIR` to the absolute directory containing `index.html`. An explicitly configured missing or incomplete build prevents startup. With no setting and no build directory, API-only development remains available. Restart the server after adding a build to an API-only source directory.
- Configure HTTPS and a same-origin reverse proxy forwarding requests to FastAPI. Keep PostgreSQL and the API off the public network. Static responses use `Cache-Control: no-cache` with conditional requests so browsers revalidate files across deployments.

After installing dependencies, configuring the server environment, and applying migrations, run the following from the repository root to build the client and serve the complete application:

```bash
cd client
npm run build
cd ../server
uv run --no-sync uvicorn app.main:app --no-access-log --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
```

Open **http://localhost:8000**. FastAPI serves both the built client and the API from this address.

For a single Nginx proxy receiving client connections directly, use the
following forwarding settings in the HTTPS server block. Add the request
admission policy below before exposing the listener.

```nginx
location / {
	proxy_pass http://127.0.0.1:8000;
	proxy_set_header Host $host;
	# Give each client its own address budget and replace any client-supplied address.
	proxy_set_header X-Forwarded-For $remote_addr;
	proxy_set_header X-Real-IP $remote_addr;
	proxy_set_header Forwarded "";
	proxy_set_header X-Forwarded-Host "";
	proxy_set_header X-Forwarded-Proto $scheme;
	# Deliver Ask the Agent streaming responses as they arrive.
	proxy_buffering off;
}
```

Nginx [replaces the named request headers](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header) with these values. Use `$remote_addr` here rather than passing the incoming `X-Forwarded-For`: a caller must not choose the address used for sign-in throttling. Uvicorn then resolves the forwarded address before the application's limiter runs. Clients with different public IP addresses have independent address budgets; clients sharing a public IP still share that budget. The API also applies per-identity and aggregate sensitive-route limits within each process.

Keep the API bound to loopback and do not use `--forwarded-allow-ips='*'`. If Nginx runs on another host, explicitly allow only that proxy's address and restrict API network access to it. If another load balancer or CDN sits in front of Nginx, configure Nginx's real-IP handling for that deployment's exact trusted proxy addresses first, so `$remote_addr` represents the client rather than the upstream proxy.

For a proxy chain, restrict the inner listener to the approved outer gateway.
Configure the outer gateway to replace client-supplied forwarding headers with
values derived from its connection. Configure Nginx to accept those values
only from that gateway's addresses, then send a single canonical address to
Uvicorn. Derive the effective request scheme from the trusted TLS termination
point. [Nginx real-IP configuration](https://nginx.org/en/docs/http/ngx_http_realip_module.html)

Before rollout, run `nginx -t` on the deployment host and verify the path through the HTTPS proxy in an isolated staging environment. With `AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE=2`, check that:

- Three invalid login attempts from one public IP return `401`, `401`, then `429` with `Retry-After`.
- A different public IP can still make its first login attempt without receiving `429`, provided the global budget is available.
- Rotating client-supplied `X-Forwarded-For` values from the first public IP does not bypass its exhausted budget.

Restore the intended limit after this check.

For a custom production deployment, explicitly set `ENV=PRODUCTION` and
`SESSION_COOKIE_SECURE=true`. Production defaults to private discovery and
disabled self-registration. Keep the frontend and API on the same origin and
allow only known proxies to set the effective request scheme and client address.
Before rollout, verify through the actual HTTPS hostname that:

- Responses from both the app and the proxy include one referrer policy and
  `X-Content-Type-Options: nosniff`. The HTTPS proxy owns HSTS. A configured OIDC
  callback retains its `no-referrer` response policy.
- A signed-in same-origin write succeeds and the same request with an
  unrelated Origin is refused, including when forwarded headers are supplied
  by the client.
- Requests over the configured ingress body limit get 413. Check the shared
  429 threshold across API processes and recover after draining the test burst.
- Liveness remains healthy during an isolated database outage, readiness becomes
  unavailable and recovers when the database returns. Ensure the probes are
  reachable only through their intended operations path.

See [server/README.md](../server/README.md) for API routes and ownership rules.

### Shared request admission

Apply the following policy at the first gateway that sees all traffic for the
deployment. The single-proxy Compose profile implements these values. For
standalone Nginx, carry over the `http`-level shared zones and the HTTPS
location limits, adapting the upstream address and certificate paths. Use the
same policy when qualifying a managed gateway or a deployment with multiple
proxy instances. [Nginx shared zones](../deploy/docker/nginx.conf) · [HTTPS locations](../deploy/docker/site.conf.template)

| Scope | Edge rate and immediate burst | Whole request body |
| --- | --- | --- |
| All proxied HTTPS traffic | 60 requests/second per site, burst 120 | 32 MiB by default |
| Login, registration and OIDC sign-in initiation | 4 requests/second per client IP, burst 8, plus the site budget | 64 KiB |

Use the same ceilings for `/api` aliases and streamed request bodies without a
declared length. Excess bodies receive 413. Smaller application upload limits
still apply to their own routes. Edge rate denials receive 429. Keep the origin
listener private so all public API callers traverse the gateway.

One Nginx instance shares its zones across its workers and upstream API
replicas. With multiple proxy instances, place the aggregate limiter before
traffic fans out or use a gateway with shared counters. Separate proxies each
configured for 60 requests/second give the fleet approximately 60 times the
number of proxies, with a burst allowance at each. Use the same approach when
you need a fleet-wide per-IP or per-identity quota. Apply identity quotas only
after the gateway verifies the identity.

The application still keeps rolling-minute counters per API process. Defaults
are 10 per IP for authentication, 20 per IP for expensive requests and scan
submission, 60 per IP for MCP and scan polling, and 600 across all protected
requests in the process. Cookie-authenticated work and MCP also have identity
budgets. People behind one NAT share an address budget. Size the authentication
limit for expected concurrent sign-ins behind that NAT, including retries, and
retain the deployment-wide ceiling. Start with `AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE`
for the application guard. If the gateway's burst is also too small, tune its
authentication allowance separately from the site budget and retest.

Before enabling public traffic, exercise the actual topology in staging:

1. Use two clients with distinct connection addresses and a pair sharing one
   address. Confirm clients on different addresses have separate IP budgets,
   shared-address users can complete the expected peak sign-in flow, and caller
   `X-Forwarded-For`, `X-Real-IP` and `Forwarded` values do not change either result.
2. With traffic reaching at least two API processes, confirm the combined
   gateway budget across them. Record the observed 429, retry header and recovery
   after traffic subsides. Repeat across gateway replicas where deployed.
3. Check small accepted requests and 413 above each body ceiling using actual
   HTTPS routes, including a chunked body. Check both spellings of sensitive
   routes and retry the probes after any proxy or load-balancer change.

### Protect the installation key

Store `ENCRYPTION_KEY` in the deployment's secret store, restrict access to
the API and workers that require it, and keep a protected backup. Retain the
matching key when restoring the application database. The key protects stored
Source System credentials and also signs sessions and workflow confirmations.
A key change invalidates sessions and outstanding signed requests. Existing
connector secrets encrypted with the old key still require that key.

If the key may have been exposed, revoke and rotate affected provider credentials
and plan a coordinated key change. Pause the API and workers, plan to resupply
all encrypted connector credentials under the replacement key, and update
every process to use it. Verify sign-in and connector access before reopening
the service. Treat database backups containing old ciphertext and copies of
the old key as sensitive. Do not copy secret files into release exports.

### Operational logging

The API, metadata worker and scheduler write operational logs to stdout. Set
`ENV=PRODUCTION` for one JSON object per record. Development uses readable text.
Set `LOG_LEVEL` to `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. The
default is `INFO`. `DEBUG` expands Marketplace and Uvicorn diagnostics while
third-party loggers retain their existing levels or the INFO default. For
programmatic Uvicorn launches, call `app.core.logging.configure_logging()`
before `uvicorn.run(..., log_config=None, access_log=False)`.
The local Uvicorn reload supervisor still controls its own bootstrap messages.

A hosting launcher can write bootstrap progress as JSON `startup.progress` records
at INFO level on stdout, using only Python's standard library before application
dependencies have been verified. Failed checks retain their nonzero exit codes
and stderr diagnostics. Azure App Service classifies stderr console output as
Error, so routine startup progress must not be redirected there.

The same sanitized operational records are also saved to private local files
under `server/var/logging/` by default, grouped by UTC date and process.
Set `LOGGING_DIRECTORY` to use a different directory, such as a persistent volume.
To send those records to Azure Blob Storage, set these environment variables on
the processes that produce the logs.

```dotenv
LOGGING_STORAGE=azure
LOGGING_AZURE_ACCOUNT_URL=https://youraccount.blob.core.windows.net
# Optional, defaults to logging
LOGGING_AZURE_CONTAINER=logging
# Optional, selects a user-assigned managed identity
LOGGING_AZURE_CLIENT_ID=
```

Provision a private container and grant the App Service runtime identity
Storage Blob Data Contributor access. Logs are uploaded in batches to unique
`YYYY/MM/DD/<timestamp>-<id>.log` blobs. Azure delivery uses a bounded in-memory
queue. A storage outage, full queue or interrupted process can lose queued
records. Stdout remains available in both modes. Qdrant and platform logs
continue to use their own logging configuration.

Marketplace writes one HTTP completion receipt with method, status, trusted
route template or fixed category, duration, outcome and the server-generated
`X-Request-ID`. Uvicorn access logging is disabled on supported launches.
The callback access filter remains installed for legacy sinks. The application
receipt for an OIDC callback contains no request targets or provider data.
Exception diagnostics retain types and stack locations
without free-form exception text. Unreviewed library messages are recorded as
generic diagnostics with their originating logger and level. If startup fails,
check the exception type and the indicated configuration or startup function.
For example, `encryption_key` failures require checking the existing
`ENCRYPTION_KEY` configuration.

Capture worker **stdout** for new deployments. Scan benchmark readers accept
JSON records and legacy text logs. Audit and MCP database history use their
existing storage. A custom handler that bypasses the Marketplace formatter
must apply its own redaction before sending records to another sink.

### MCP HTTP ingress

Before production startup, explicitly set `MCP_ALLOWED_HOSTS` and
`MCP_ALLOWED_ORIGINS`; see the [MCP HTTP policy](mcp.md#http-origin-and-host-protection)
for syntax and development defaults. For example:

```dotenv
MCP_ALLOWED_HOSTS=["marketplace.example"]
MCP_ALLOWED_ORIGINS=["https://marketplace.example"]
```

Configure the proxy's exact public `server_name` and reject unknown virtual
hosts. Prefer forwarding that public Host. If infrastructure deliberately sends
an internal upstream authority, add **only that exact Host/port** to
`MCP_ALLOWED_HOSTS`; the browser Origin remains the public HTTPS origin.
Do not reflect arbitrary incoming Host into configuration, add `*`, or use
forwarded headers as an allowlist source. Preserve the client's Origin header;
do not strip it or rewrite an unapproved Origin into an approved one.
Keep the trusted-proxy and loopback/network restrictions above. Uvicorn may use
the trusted proxy's scheme for existing CSRF checks; the MCP allowlists themselves
do not trust forwarded Host/protocol values.

On the actual staging HTTPS/proxy path, verify before activation:

- GET and POST to `/mcp/` and `/api/mcp/`, and slashless redirects, return **403**
  for `Origin: https://unapproved.example`, both without a session and with a
  real initialized MCP session. Repeat with `Origin: null` and an empty Origin.
- An approved Origin completes initialize and a permitted tool call. A cookie
  caller retains its CSRF checks; an independent agent bearer-only client without
  Origin still works. Confirm revoked credentials and missing grants remain denied.
- Unknown upstream Hosts are rejected by the edge or receive **421** from MCP.
  Spoofed `Forwarded`/`X-Forwarded-Host` cannot make an invalid Origin or Host
  acceptable. Verify edge routing cannot redirect traffic into a different
  approved virtual host.
- OIDC login/callback and ordinary application navigation remain unaffected.

Mounted-application tests cover these policy branches and Uvicorn trusted versus
untrusted proxy-scheme handling locally. A real Nginx/Azure ingress smoke test
requires the deployment host, its TLS virtual host and real credentials; local
ASGI tests do not certify header preservation or edge routing in that environment.

## Release compatibility and reproducible packaging

The release/migration operator (not the API process) applies reviewed Alembic
migrations **before release activation**, using the migration role and the exact
release artifact, database settings and approved backup/recovery plan. Quiesce
scan writers when the pending migration requires it. Never reset, stamp over
missing revisions, or run migrations automatically during application startup.
Retained staging may prevent safe downgrade; use the migration-specific recovery
requirements rather than assuming rollback can discard that evidence.

From the source directory of an installed, locked release:

```bash
cd server
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
uv run --no-sync python -m scripts.release_preflight
```

In a packaged artifact, set `PYTHONPATH` to its
`.python_packages/lib/site-packages` and artifact root, then run
`python -m alembic upgrade head` as the migration operator. Activation runs
`python -m scripts.release_preflight` with the runtime role. The command
compares the shipped migration graph with the database ledger and checks
required schema capabilities in a read-only transaction. Exit zero and JSON
`ready: true` mean that both checks passed at the time of the probe.
Unversioned, unreadable and incompatible catalogues exit nonzero with recovery
guidance. A matching ledger from a retained pre-release catalogue still
requires a separately reviewed transition. A failed migration stops the
release job. A successful preflight is required before activation, and the API
checks compatibility again at startup. [PostgreSQL baseline](../server/migrations/README.md)

Build backend artifacts from the source directory. Use Python 3.12 and uv on
PATH. Assembly needs access to a package source with the locked runtime wheels
for the target operating system and architecture. The frontend build also needs
a supported Node.js/npm pair and access to its locked packages. Supply database
settings only for the isolated startup test.

```bash
uv run --no-project --python 3.12 python server/scripts/package_release.py --output /tmp/marketplace-release-a
uv run --no-project --python 3.12 python server/scripts/package_release.py --output /tmp/marketplace-release-b
cmp /tmp/marketplace-release-a/dependency-manifest.json /tmp/marketplace-release-b/dependency-manifest.json
```

Choose new output paths: existing artifacts are never overwritten. Add
`--extra model-runtime` to **both** commands for the optional local model runtime.
The default is runtime dependencies only, without the dev group. Locked, offline
uv export retains markers, direct wheel URLs and hashes, including the explicitly
scoped Linux CPU Torch source. Hash-verified, wheel-only `uv pip sync` installs
that export; there is no independent unlocked `pip install` or source-build
dependency resolution. Unsupported wheel/platform combinations fail rather than
silently selecting different versions. CI's `uv sync --locked --group dev` uses
the same canonical lock; deployment validates the actual runtime artifact.

The deterministic manifest records the lock hash, Python patch version,
implementation, OS, architecture, extras, and sorted installed name/version pairs.
Equivalent selections must match byte-for-byte. Different Python/platform markers
and native wheels can legitimately change the manifest; qualify each target
separately and compare like-for-like. Before publishing a release, follow the
[supply-chain review](release-supply-chain.md) for the exact source export or
binary artifact. This is dependency reproducibility, not
byte-identical compiled wheels, frontend or Qdrant binaries.

Only application code/resources, migrations, scripts, certificates and release
configuration are copied. Local `.env`, environments, tests, caches and retained
data are excluded. The source lock and exported runtime lock are retained.
Disable App Service/Oryx build automation (`SCM_DO_BUILD_DURING_DEPLOYMENT=false`,
`ENABLE_ORYX_BUILD=false`) so it does not re-resolve the shipped pyproject.
Supply runtime configuration through deployment secrets, not artifact `.env`.

Assembly validates application creation, OpenAPI, all migration imports and the
installed manifest in a clean interpreter using **only artifact dependencies**.
This import check uses synthetic database settings and does not connect to
PostgreSQL.
For real isolated startup, provide connection settings for a loopback PostgreSQL
16+ database whose name ends in `_test`, then run:

```bash
uv run --no-project --python 3.12 python server/scripts/validate_release.py /tmp/marketplace-release-a --startup
```

The validator creates and removes only a uniquely owned test schema, applies
the complete migrations transactionally, and checks preflight, real lifespan,
health and OpenAPI. It never resets the database or reads the public catalogue.
Workers/model downloads/provider calls are opted out during this smoke check;
production queues and provider readiness still require their existing checks.
A deployment pipeline can compare two manifests and run this check against a disposable
PostgreSQL service before any deployment action.

For package downloads, the packager uses the documented `UV_NATIVE_TLS=true` system
trust setting; an approved `SSL_CERT_FILE` is retained. Never disable certificate
verification; packaging rejects `UV_INSECURE_HOST`. If public downloads are inaccessible, pass `--index-url` with the
approved HTTPS mirror and provide `UV_INDEX_CORPORATE_USERNAME` /
`UV_INDEX_CORPORATE_PASSWORD` through the established secret configuration.
The mirror receives a locked, hashed requirements export instead of direct public
wheel URLs and must supply identical hashes (including CPU model wheels).
Credentials never enter command URLs, the lock or manifest. HTTP 403 is an
access/authorization failure, not a reason to bypass TLS or change versions.
Configure registry credentials and certificate trust in the operator environment. [Server setup](installation.md#server-setup)

## Durable AI mapping worker

Normal API startup automatically
supervises the worker shared by Business Term-to-Asset, Business Layer-to-Logical
Data Model and Logical Data Model-to-Asset analyses. It restarts after unexpected
exit and stops with the API. No Azure-specific startup command is required.

Keep `AI_MAPPING_WORKER_AUTOSTART=true` (the default) unless a separate process
manager runs `python -m scripts.ai_mapping_worker` from the deployed server
directory, with the same database, provider credentials and Python environment
as the API. In that case, set `AI_MAPPING_WORKER_AUTOSTART=false` on the API.
This setting is independent of the metadata scan worker's
`SYNC_WORKER_AUTOSTART` opt-out.

API replicas may each supervise a mapper; the PostgreSQL advisory lock
serializes provider calls across all three queues. All replicas and external
workers must use the same PostgreSQL primary. Abandoned running analyses become
failed/incomplete when a replacement worker acquires the lock; committed
proposals remain available, and provider calls are not automatically repeated.
See the [AI mapper reference](../server/app/glossaries/ai_mapping/README.md) for
polling settings, log identities and retry behavior.

## Outbound API CA certificates

Keep TLS verification enabled in every production deployment:

```dotenv
VERIFY_TLS=true
# Optional: EXTRA_CA_CERTS=/path/to/operator-managed/root-ca.pem
```

For deployments that need a private CA, mount or provision the approved PEM file outside the application artifact and set `EXTRA_CA_CERTS` to that path. Before redeploying an existing instance, update any setting that points to a certificate inside the old artifact.

`EXTRA_CA_CERTS` optionally accepts multiple comma-separated PEM paths. It extends
normal trust; it never replaces public CA trust or changes API endpoints.
Application startup validates every configured file and atomically regenerates
`/home/site/wwwroot/.certificates/ca-bundle.pem` from system/public CA roots,
certifi and the configured certificates. Ensure the application can create and
write that directory. Restart after changing CA files or configuration.
Missing, unreadable, empty or malformed PEM files stop startup.

Without `EXTRA_CA_CERTS`, clients use normal default verification. The setting is
scoped to the application's generation, hosted embedding and Unity Catalog REST
clients, not database, identity-provider, storage or other infrastructure clients.
Startup logs the count of additional trusted certificates without their contents.

`VERIFY_TLS=false` is a development-only debugging escape hatch that exposes
connections to TLS interception / man-in-the-middle attacks. Production startup
rejects it even when extra CA certificates are configured. Trust an approved CA
bundle instead; do not modify certifi in place or disable process-wide TLS.

## Azure App Service health check

In **App Service → Monitoring → Health check**, enable the check and set the
path to `/api/health`. Save the configuration. The endpoint returns HTTP 200
with `{"status":"healthy"}` without authentication or redirects, in both public
and private access modes. `/health` is also available through the existing
unprefixed API convention. Both paths are excluded from OpenAPI and responses
use `Cache-Control: no-store`.

This is a lightweight API availability check, not a dependency readiness check:
it does not query PostgreSQL, Qdrant or AI providers. Normal application startup
validation still applies; this endpoint cannot make a process with failed
startup healthy. If App Service platform authentication or network restrictions
are enabled, ensure Azure's health probes can reach the endpoint without an
interactive sign-in.

## Source System outbound access

Set the same operator-managed `SOURCE_EGRESS_ALLOWLIST` on the API and every
scan, lineage, and runtime worker. Production denies all Source System
connections when the list is unset. Development leaves them unrestricted when
unset. An explicit JSON array enables the policy in any environment. Use exact
host and port pairs, bracket IPv6 addresses, and list operator-configured ODBC
DSNs by name. An empty array denies all Source System connections.

```dotenv
SOURCE_EGRESS_ALLOWLIST=["warehouse.example.net:443","metadata-db.example.net:5432","odbc:ReportingDSN"]
```

Production connection tests and scan workers require authenticated TLS for
MySQL, MariaDB, PostgreSQL, MongoDB, and SQL Server, including connections saved
before this check was introduced. Set MySQL and MariaDB to `verify_identity`
with server certificate verification enabled. Use `verify-full` for PostgreSQL
(the default when no mode is stored). Enable TLS for MongoDB. For SQL Server,
enable encryption and disable Trust server certificate. Configure trust for the
source certificate on the API and worker hosts and use a hostname that matches
the certificate. Update any saved settings that fail this policy before retrying
their connection tests or scans.

When the allowlist is active, MongoDB connects directly to one approved host
and port. Disable SRV discovery and configure a member or router that can serve
the metadata reads. A configured replica-set name can still verify membership.
The connector stays on the configured endpoint through topology changes, so it
does not fail over to another member.

Source System administrators must enter a new credential when changing the
connection identity. Use the full connection save to submit the new settings
and credential together. Review existing Source System destinations before
populating the allowlist. Include both connection tests and an actual worker
scan when checking the rollout.

Enforce a default-deny network egress policy for API and worker runtimes, with
exceptions for their required infrastructure and approved Source Systems.
Control DNS and the destination addresses and ports at the network boundary.
The application checks the configured endpoint or DSN name. DNS resolution and
ODBC driver configuration require network controls. With an active allowlist,
MongoDB stays on its approved host and port and disables SRV discovery. Apply
destination policy at the host or network layer.

### Verify source egress in staging

Repeat these checks from the API runtime and every worker runtime that can open
source connections. Use dedicated accounts and synthetic data. Record provider
and driver versions, test results and firewall decisions without retaining
credentials, request URLs with query strings, or provider response bodies.

| Check | Expected evidence |
| --- | --- |
| Approved endpoint and port | An approved connection test and an actual scan succeed. An unlisted host or different port fails without reaching a source transport. |
| DNS and network boundary | The approved resolver returns only approved addresses for source names. The network policy denies connections to addresses outside the approved set, including after DNS or provider topology changes. Test against a controlled destination. |
| Driver discovery and redirects | For MongoDB, verify the connector stays on the approved host and rejects SRV discovery. For ODBC, verify the DSN's endpoint, TLS options and any failover settings. For other native drivers, include server-directed redirects, listeners or replicas where applicable. Databricks and Soda HTTP redirects must end the request. |
| TLS | The approved CA and hostname succeed. An untrusted certificate and a hostname mismatch fail. Verify the actual driver or DSN mode, especially for connectors using native drivers. |
| Least privilege | Use a metadata reader limited to the intended schemas, catalogs or collections. Verify that unrelated data and write operations are denied at the provider. Test Databricks view deployment separately with a principal limited to the designated destination. |
| Timeouts and redaction | Verify connection and query deadlines using a slow staging test fixture. Check API errors, scan receipts and debug logs with synthetic secrets and confirm that only safe diagnostics remain. |

## Public discovery and private entry

Choose both settings explicitly in production. Omitting either value or leaving
it blank selects its default, including with `ENV=PRODUCTION`.

| Setting | Default | Effect |
| --- | --- | --- |
| `MARKETPLACE_ACCESS_MODE` | `private` in production, `public` in development | Private mode requires sign-in for catalogue discovery. Set `public` explicitly to allow anonymous discovery in production. |
| `REGISTRATION_ENABLED` | `false` in production, `true` in development | Set `true` explicitly to allow local self-registration in production with `AUTH_MODE=local` or `hybrid`. Existing sign-in and OIDC provisioning have separate controls. |

For an internal installation, set the following on each API instance and
restart or redeploy it.

```dotenv
MARKETPLACE_ACCESS_MODE=private
REGISTRATION_ENABLED=false
```

These settings control application access. Manage inbound network access
separately. OIDC-only mode already disables local registration. If accounts
should be provisioned by administrators only, also check the independent
[OIDC provisioning policy](oidc-authentication.md#user-identity-and-provisioning).

Before enabling public mode, review the data in the catalogue. Anonymous
discovery includes published Data Products regardless of classification,
Use Cases in all lifecycle states, discoverable Asset metadata and active
Tags. Public Glossaries and Collections expose published Business Terms when
their authoritative definitions are also public. Approved Critical Data
Elements follow the visibility of their linked Business Terms. Classification
labels describe governance metadata. To require sign-in for these catalogue
projections, use private mode.

### Verify an internal installation through ingress

Use the deployed HTTPS address in staging or during rollout acceptance. Use a
fresh browser session for anonymous checks and repeat the checks for each
exposed ingress.

1. Open the catalogue while signed out. Confirm that Marketplace requires sign-in.
2. Check both `/config/public` and `/api/config/public`. If the ingress exposes
   them without authentication, verify that each response reports
   `access_mode: "private"` and `registration_enabled: false`.
3. Request `/public/data-products` and `/api/public/data-products` without a
   session. Marketplace returns HTTP 401 and no catalogue content.
4. In staging, submit a valid synthetic registration to both `/auth/register`
   and `/api/auth/register`. Use a unique test identity so that a duplicate
   username cannot mask open registration. Marketplace returns HTTP 403 with
   `Registration is disabled` for local or hybrid mode and
   `Local authentication is disabled` for OIDC-only mode. If an ingress
   authentication layer intercepts the requests, confirm its denial separately
   and verify Marketplace's settings and responses in staging.
5. Sign in with an existing authorized account and confirm that the catalogue
   loads.

## Application database deadlines

The shared API/worker engine uses validated finite PostgreSQL connection and session limits.
The `.env.example` values are **development starting points**, not measured production
budgets. Before rollout, record representative query/transaction latency, lock contention,
concurrency and cleanup time, then set:

| Setting                      | Development default | Purpose                                             |
| ---------------------------- | ------------------- | --------------------------------------------------- |
| `DB_CONNECT_TIMEOUT_SECONDS` | 5                   | Establishing a database connection                  |
| `DB_READ_TIMEOUT_SECONDS`    | 10                  | TCP keepalive idle budget                           |
| `DB_WRITE_TIMEOUT_SECONDS`   | 10                  | TCP keepalive probe interval                        |
| `DB_POOL_TIMEOUT_SECONDS`    | 5                   | Waiting for an available pooled connection          |
| `DB_SELECT_TIMEOUT_MS`       | 5000                | PostgreSQL statement timeout for all SQL statements |
| `DB_LOCK_TIMEOUT_SECONDS`    | 3                   | PostgreSQL lock acquisition timeout                 |

All settings must be positive integers. Seconds are bounded at 300, SELECT milliseconds
at 300000. For configuration compatibility, statement and lock budgets must remain
strictly shorter than the configured read interval. This validation does not turn
TCP keepalives into an SQL read timeout.
Invalid settings abort application import/startup with a sanitized configuration error.
Restart API and worker processes after changes; newly created/reconnected physical
connections receive the session budgets.

These are connection-liveness, per-statement and per-lock limits, **not a whole-request or whole-transaction
wall-clock deadline**. Multiple statements, pool acquisition, reconnects, rollback and
lease release can each consume time. Choose budgets below the relevant request/generation
and shutdown deadlines, leaving explicit room for transaction draining and cleanup.
A PostgreSQL lock or statement timeout aborts the transaction; service transaction owners
must roll back the whole failed workflow. Psycopg/libpq does not expose independent
socket read/write deadlines. The retained read/write settings configure TCP keepalive
idle/probe intervals, with one probe, and `tcp_user_timeout` uses their maximum in
milliseconds. These detect broken network connections, not slow SQL; operating-system
support determines their exact behavior. PostgreSQL `statement_timeout` bounds SQL.
Network failures invalidate the connection; a failed COMMIT
can have an unknown durable outcome. Do not blindly retry non-idempotent writes; use
caller-scoped recovery keys where supported.

Cancellation continues to drain synchronous work before releasing transaction resources.
During a database outage, generation-lease deletion may also fail;
the existing expiry remains the crash-recovery mechanism. Do not treat a timeout as proof
that a lease was deleted or an operation was unperformed. The historical
`DB_SELECT_TIMEOUT_MS` name is retained for configuration compatibility, but now sets
`statement_timeout` for both reads and writes. It is not a transaction or application
stream deadline. Review multi-statement workflows separately.

Alembic's operator engine, external source-system scanners and explicit test/operator
engines do not inherit these application session limits. Plan finite operator connection,
lock and execution budgets independently for the approved migration/scan workload; do
not increase API budgets merely to accommodate a migration. No database schema change
is required. Deployment connection/TLS policy and production capacity tuning remain
separate release checks.

See the [libpq connection parameters](https://www.postgresql.org/docs/16/libpq-connect.html#LIBPQ-PARAMKEYWORDS)
and [PostgreSQL timeout settings](https://www.postgresql.org/docs/16/runtime-config-client.html#RUNTIME-CONFIG-CLIENT-STATEMENT).
