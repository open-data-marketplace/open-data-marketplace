# Remote DuckDB over Quack

Marketplace connects to a running DuckDB service, using a dedicated in-memory client and the official `duckdb==2.0.1` Python package. It never opens or copies a server database file. Marketplace's application database remains MySQL.

The connector uses `quack_query` for **every** discovery query. Catalogs, schemas, table/view metadata, columns and constraints describe the remote server, not the client's `memory` catalog. It does not query business rows or compute row counts. A token may permit writes on the server: metadata-only SQL is the adapter's behavior, not an authorization restriction imposed by that token.

## Provisioning

Quack is experimental; use a matching, tested DuckDB/Quack build. Before starting the API and worker, provision the signed core extensions under their operating-system user:

```bash
cd server
uv sync --locked
uv run python -m app.connectors.duckdb_quack.provision
```

This explicit deployment step installs `httpfs` and `quack`. Runtime connections only load already installed extensions; automatic installation/loading is disabled. For deployments without outbound internet, package the signed extension cache produced for the same DuckDB version, operating system and architecture, and make it available to the API/worker user. Do not enable unsigned extensions or perform runtime downloads to work around packaging errors. Provisioning errors should be resolved during deployment.

## Configuration

Choose **DuckDB (Quack)**. Set host, port (9494), authentication token, and optionally an exact remote catalog and schema names. The token uses Marketplace's existing encrypted credential store and is never returned in configuration responses. Leave it blank when editing to preserve it. There is no SQL username or database-file setting.

TLS is enabled by default with certificate verification. An administrator may provide an approved SHA-256 certificate fingerprint for a self-signed server. Plain transport is accepted only when explicitly selected for literal localhost/loopback endpoints. Obtain certificate pins through a trusted channel. Container `localhost` refers to the container, not the host; configure networking rather than making the service public automatically.

HTTP request timeout is configurable from 1–120 seconds (default 10). Transport retries are disabled so the shared job lifecycle controls retry. This bounds stalled HTTP requests, **not total SQL execution time**. Quack heartbeat leases are not SQL deadlines. Cancellation is cooperative between requests and result batches; an in-flight native call may complete before cancellation is observed.

## Metadata and persistence

The connector imports remote catalog → schema → table/view → column containment, full native types, supplied comments, defaults, nullability, ordered primary/foreign keys, unique/check constraints and available indexes. View definitions are opt-in; disabling collection preserves prior stored definitions and does not fetch them again. Internal/system and temporary objects are excluded. Foreign keys remain structural relationships, not data-flow lineage. Native lineage collection is unsupported; definitions are not parsed to invent dependencies.

Domain assignment uses the source's single Data Domain. Optional catalog/schema selection narrows discovery without invoking Unity Catalog's domain-mapping workflow. Shared worker persistence, field ownership, progress, authorization and scan leases apply. Missing detection is certified only for fully enumerated schemas whose relation listing remains unchanged across metadata retrieval. A schema failure does not certify missing objects or stop other accessible schemas. Catalog/schema disappearance is conservatively not reconciled without complete container evidence. Metadata enumeration is not a transactional source snapshot.

DuckDB metadata exposes internal OIDs, without a durable UUID contract. Persistent identity therefore uses source-scoped, encoded **remote qualified locators**, never client attachment aliases or OIDs. Repeated scans are stable; table/view evolution at the same locator shares a relation identity. Names in different schemas/catalogs remain distinct and manual assets are never adopted by name. **A rename cannot be reliably linked to its former identity, and delete/recreate at an identical locator cannot be distinguished from continuity.** Columns similarly use exact names rather than guessed rename matching. Do not rely on this connector for stable-ID replacement guarantees. OIDs are retained only as observational metadata and used to detect changes within discovery.

## Opt-in live validation

Provide `QUACK_E2E_TOKEN` through the environment, and optionally `QUACK_E2E_HOST`/`QUACK_E2E_PORT`. Never put tokens in tracked files. The isolated MySQL integration test uses a disposable test database while querying the real remote service:

```bash
cd server
uv run pytest tests/connectors/duckdb_quack/test_duckdb_quack_connector.py
uv run pytest tests/connectors/duckdb_quack/test_duckdb_quack_live_mysql.py
```

Database tests require the repository's configured MySQL test administrator and a database name ending in `_test`. They must not target the development application database. Browser validation additionally requires `QUACK_E2E_LIVE=1`, `MARKETPLACE_E2E_USERNAME`, `MARKETPLACE_E2E_PASSWORD` and the real development `E2E_BASE_URL`:

```bash
cd client
npx playwright test e2e/duckdb-live.spec.mjs
```

See [Quack overview](https://duckdb.org/docs/2.0/quack/overview), [reference](https://duckdb.org/docs/2.0/quack/reference) and [security](https://duckdb.org/docs/2.0/quack/security) for protocol and deployment details.
