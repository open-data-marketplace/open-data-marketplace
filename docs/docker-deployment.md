# Linux Docker deployment

The reference runs on one Docker host. It uses one ODM image for the API,
metadata scan worker and migration job. The API serves the compiled Vue client
and the REST API on the same origin. Nginx terminates HTTPS. PostgreSQL 16 holds
the authoritative catalogue, including users, permissions, releases, jobs
and audit history. Maintenance takes the single-host service offline.

Native Linux x86-64 is the release acceptance target. Use Docker Engine 28 or
newer with BuildKit and Docker Compose v2.33 or newer, or its compatible v5
successor. The images use Python 3.12 and Node 24, pinned by digest. Operators
install neither language runtime on the host. See the release acceptance
receipt for the exact versions, execution architecture and scenarios verified.

## Obtain the image and deployment files

Use the release archive and the deployment files from the same candidate. Verify
its published checksum and load it with `docker load -i odm-linux-amd64.tar`.
Set `ODM_IMAGE` to the loaded tag or a reviewed digest. The reference Compose
file has no build definitions and no source-code mounts. Supply the entire
`deploy/docker` directory, including its dotfile example and PostgreSQL and
Nginx configuration.

Maintainers can build the archive from a reviewed source checkout:

```bash
docker buildx build --platform linux/amd64 --load \
  --build-arg ODM_REVISION="$(git rev-parse HEAD)" \
  --build-arg ODM_VERSION=0.1.0 -t odm-local:release .
docker save --platform linux/amd64 -o odm-linux-amd64.tar odm-local:release
sha256sum odm-linux-amd64.tar
```

The build uses `npm ci` and wheel-only `uv sync --locked --no-dev`. Image
assembly requires public package availability, the pinned base images and the
source. PostgreSQL, dotenv, encryption secrets and providers enter at runtime.
The image includes its Python dependency manifest at
`/opt/odm/dependency-manifest.json`. To update base images, resolve the new
multi-platform digest, review it, rerun the independent-build comparison and
qualify the new artifact with the full acceptance suite. Review the artifact's
SBOM and redistribution obligations separately from the source release.
[Release supply-chain review](release-supply-chain.md)

## Configure runtime secrets and TLS

Run the remaining commands from the supplied deployment directory.

1. Copy `.env.example` to `.env`. Set `ODM_IMAGE`, `ODM_HOSTNAME` and
   `ODM_PUBLIC_AUTHORITY`. The latter is the external hostname with an explicit
   port only when HTTPS uses a nonstandard port. Keep loopback binding until
   ingress and TLS are verified, then set the exact public-facing interface.
   Concurrent installations require separate project names, ports and nonoverlapping
   `ODM_EDGE_SUBNET`, `ODM_EDGE_POOL` and `ODM_PROXY_IP` settings.
2. Place the operator-issued certificate chain and key in `secrets/proxy.crt`
   and `secrets/proxy.key`. Set DNS to the chosen host. Swap certificates and
   recreate the proxy during renewal. For PostgreSQL use `secrets/db.crt`,
   `secrets/db.key` and `secrets/db-ca.crt`. Issue the database certificate
   with DNS SAN `db`; the database role containers enforce `verify-full`.
3. Create distinct high-entropy `bootstrap-password`, `migration-password`
   and `runtime-password` files in `secrets/`. Create a Fernet key at
   `secrets/encryption-key` with
   `openssl rand -base64 32 | tr '/+' '_-'`. Keep the original value across
   recreation and restore. Set the containing directory to mode 0700 and
   grant read access on mounted files to the container users that require them.
   Compose file-backed secrets use host file permissions. For example, use
   mode 0444 inside the operator-only directory if the container and host IDs
   are different. Keep the directory out of version control and build contexts.
4. Keep local authentication, closed registration and private discovery for
   this profile unless you have an independently qualified configuration.
   Add exact `host:port` entries to the JSON `SOURCE_EGRESS_ALLOWLIST` before
   configuring a connector. The empty list denies connector destinations.
   Gate external network access for the Docker host with its firewall or
   equivalent policies. The API and scan worker have an outbound network to
   support operator-approved connectors and integrations.

Use a protected password manager or secret provisioning system for these
files. The configuration carries file paths and public names. Restoring a key
from an unrelated installation prevents reuse of stored encrypted credentials.
The PostgreSQL bootstrap role initializes the cluster and creates two roles.
The migration role owns the database and applies DDL. The runtime role can read
the migration revision and read or change application data. It cannot change
the schema, migration revision, database or cluster roles. PostgreSQL's local
operator socket uses peer authentication. TCP access uses TLS and SCRAM.

## Migrate and start

```bash
docker compose config --quiet
docker compose up -d --no-build --wait --wait-timeout 240
docker compose ps -a
docker compose logs migrate
docker compose run --rm --no-deps api admin your-username you@example.org
```

The first-admin command prompts on the terminal and refuses to replace or
promote an account. It is an operator action and creates an audit record. Never
pass the password as a command argument. Use the resulting account over
HTTPS. The API keeps its schema guard and refuses to start against an
unversioned or incompatible database. Compose starts the API and worker after
the one-shot migration succeeds. If initial database setup failed, inspect the
database log and repair the cluster or use a new verified-empty volume for a
fresh install. A failed initialization can leave PostgreSQL files behind.

## Verify and operate

```bash
docker compose exec -T api /usr/local/bin/odm health api
docker compose exec -T worker /usr/local/bin/odm health worker
docker compose exec -T worker /usr/local/bin/odm health queue
docker compose logs --since 15m api worker proxy
```

- **Liveness** on the private API listener is `GET /health`. It answers after
  successful startup without reaching PostgreSQL. **Readiness** on `/ready`
  checks PostgreSQL via the actual application pool with bounded timeouts. It
  returns 503 during an outage and recovers when PostgreSQL is reachable.
  Worker freshness comes from its last successful poll or completed work unit,
  plus database connectivity. The freshness window should exceed the normal
  time of a single scan; a stale result calls for checking logs and leases.
- **Worker loss** delays jobs and does not change API readiness. Pending work
  stays queued. A killed ordinary PostgreSQL scan becomes failed once its lease
  expires. The replacement worker fences the old run and a deliberate retry
  reuses existing Asset identities. Staged Unity work has its existing
  resumable lease semantics. This deployment's reference scan uses PostgreSQL.
  The worker gets up to 90 seconds to observe cancellation and finish or roll
  back a safe unit. API requests get 30 seconds to drain inside a 45-second
  container stop window.
- **Ingress** owns the HTTP 308 redirect, hostname checks, forwarded-header
  replacement and request admission. One proxy instance shares its site budget
  across Nginx workers and upstream API processes. The proxy applies separate
  per-address budgets to authentication requests. Nginx
  returns 421 for an unexpected host, 413 above the body limit and 429 with
  `Retry-After: 1` for an edge rate denial. The app supplies its own retry interval
  for app rate denials. [Exact budgets and staging checks](deployment.md#shared-request-admission)
  Uvicorn trusts forwarded addresses from the proxy IP only. The API owns
  CSRF, secure cookies, session revocation and route permissions. Nginx adds
  HSTS on HTTPS and emits the browser security headers on upstream and
  proxy-generated responses. It preserves any route-specific referrer policy.
  Nginx streams responses and uses a 180-second upstream read inactivity timeout.
  If you add proxy replicas, enforce the aggregate cap in a shared upstream
  gateway. If you add API processes, enforce any required deployment-wide
  sensitive-route or identity quotas at a shared layer because the application's
  counters are per process. Use the rate-limit settings documented in
  [the Compose environment template](../deploy/docker/.env.example) to tune
  application budgets. Apply changes to the API service and validate the
  expected sign-in peak for clients sharing a public IP.
- **Private diagnostics** are reachable using Docker access. The edge blocks
  the health and readiness endpoints, interactive API docs and OpenAPI in the
  default profile. The Developer Portal's live reference reads OpenAPI, so
  integrators can use the [External Application API guide](application-data-product-api.md)
  with this edge configuration. Operators who need interactive documentation
  can use a separate authorized tunnel or explicit private ingress override.
  Nginx does not
  eject a live upstream merely because Docker reports it unhealthy. Requests
  that depend on the database may return a safe app 500 while the same-origin
  static shell is still available. If the API process is absent, Nginx can
  return 502. Compose health status does not itself restart a process.
- **Signals** include request ID, bounded route, status and duration in
  application logs, plus timing and admission records in proxy logs. The
  queue command reports a capped active count and oldest queued age. Worker
  logs contain scan phases and outcomes. Restrict log access to operators
  and retain logs off-host if required. The application and proxy rotate
  local logs through Docker.
- **Optional services** remain independently configured. The reference ships
  without semantic indexing, model weights, an AI provider or an external
  identity provider. The core catalogue and scan worker can operate without
  them. Use the signed-in semantic services settings for capability status and
  [AI data handling guidance](agentic-chat.md) before enabling a provider.
  External OIDC, SQL Server native drivers and public certificate issuance
  need separate validation.

## Backup, restore, upgrade and rollback

For a consistent snapshot, schedule a maintenance window, stop writers and
capture PostgreSQL and local evidence together. Use a matching PostgreSQL
major for dump and restore.

```bash
umask 077
docker compose stop proxy api worker
docker compose exec -T --user postgres db pg_dump -d marketplace -Fc --no-owner --no-acl > catalogue.dump
docker compose run --rm --no-deps -T --entrypoint tar api -C /var/lib/odm/evidence -cf - . > evidence.tar
```

Store both archives, the protected original encryption key, runtime settings
and the role provisioning and certificate configuration in encrypted off-host
storage. Retain them according to the operator's policy and check restore
regularly. Recreate role passwords and grants independently of a database
dump. Evidence files contain authoritative attachments. A Qdrant index, when
enabled separately, is rebuildable from the catalogue. Container writable
temporary files and frontend output need no separate backup.

Restore to a **new project with empty volumes**. Start only its database, let
bootstrap provision the roles, then restore and verify before starting writers:

```bash
docker compose up -d --wait db
docker compose exec -T --user postgres db pg_restore -d marketplace \
  --role odm_migration --no-owner --no-acl --exit-on-error < catalogue.dump
docker compose run --rm --no-deps -T --entrypoint tar api -C /var/lib/odm/evidence -xf - < evidence.tar
docker compose up -d --no-build --wait --wait-timeout 240
```

Verify the revision, roles, identities, catalogue relationships, evidence,
and a newly submitted job. Keep the original stack unavailable during a
restore drill so it cannot satisfy a test by mistake.

Keep the upstream source unchanged when checking whether a restored catalogue
can rescan it without creating new assets. The PostgreSQL connector uses
provider object identifiers (OIDs). A logical restore of the upstream
PostgreSQL database can change those identifiers even when object names stay
the same. Treat source-database recovery as a separate exercise.

For upgrades, load the candidate, quiesce writes, take a pre-upgrade backup,
set the candidate `ODM_IMAGE`, and run
`docker compose run --rm --no-deps migrate`. After it succeeds, recreate
the API and worker, then start the proxy and verify. Keep the prior image and
backup together. Only use image-only rollback for a verified compatible
schema. Otherwise restore the pre-upgrade backup into fresh volumes with the
prior image and matching evidence and credentials. This takes the service
offline and discards writes after the backup. Avoid an automatic downgrade.

## Acceptance and evidence

Use `deploy/docker/acceptance.sh IMAGE NEW_OUTPUT_DIR smoke` for install, health,
TLS and port checks. Use `drills` for isolated functional and recovery tests.
This harness creates and tears down its own projects, volumes and credentials.
It consumes an image already loaded in Docker. For browser tests, build
`odm-local:acceptance-browser` with `docker build -t odm-local:acceptance-browser - < deploy/docker/browser.Dockerfile`,
install the locked client development dependencies and set `ODM_TEST_BROWSER=1`.
The browser imports the disposable CA into its own trust store. Supply
`ODM_TEST_BASELINE_IMAGE` to qualify upgrade and rollback against an explicit
prior image. The output log identifies skipped optional scenarios.

Independent acceptance loads the exact archive on a second native Linux
x86-64 environment with fresh project volumes. When dispatching Linux Docker
acceptance, supply the reviewed commit SHA as `release_revision` if it differs
from the workflow commit. Set `baseline_revision` to a known prior commit with
the same migration definitions to qualify an in-place upgrade and image-only
rollback. Without an explicit baseline, the workflow uses the parent commit
only when its migration definitions match. A fresh-install rebaseline still
runs installation, persistence and restore checks and records that the
upgrade and image rollback scenarios were skipped. Record the revisions,
platform, image ID, archive checksum, scenario outcomes and recovery timings.
Keep local evidence under `test-results/`.
Distribution of a built image requires a separate artifact-specific review.
[Release checklist](release-supply-chain.md#verify-the-exact-release-candidate) · [Binary approval](release-supply-chain.md#approve-a-binary-distribution-separately)
