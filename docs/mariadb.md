# MariaDB source systems

Choose **MariaDB** for a MariaDB 10.6+ server (live validation uses 11.8.9). The connector reuses the existing maintained `mysql-connector-python` dependency and MySQL adapter's safe SQLAlchemy URL construction, dedicated connections, bound dictionary queries, keyset paging, socket timeouts and cleanup. No new dependency or schema migration is required. Marketplace's application database remains MySQL.

## Setup

Use **connection settings → test connection → save → scan**. Supply host, port (default 3306), one database, username and password. Databases and schemas are synonyms; the connector does not create duplicate schema assets. One source-level Data Domain applies through the normal assignment mechanism. Unity Catalog's mapping workflow remains separate.

Passwords are encrypted, omitted from read responses, and retained when edits omit a replacement. TLS defaults to `verify_identity`; provide an approved CA path on the API/worker host when necessary. `required` also checks that the session negotiated an SSL cipher. Plain transport must be chosen explicitly. A container's localhost is not the Docker host; configure the appropriate reachable host/service without exposing a database listener publicly.

Connection, socket read and socket write timeouts are configurable in seconds. These are transport controls, not a total SQL execution deadline. The adapter issues metadata queries and a lightweight connection probe, without retrieving business records or calculating row counts. The source account needs appropriate database visibility/SELECT and SHOW VIEW for collected view definitions. It need not be an administrator. Missing grants produce sanitized permission errors and never authorize missing-object reconciliation after a failed scan.

## Metadata and identity

MariaDB has its own version check and dictionary adaptations:

- Indexes use MariaDB's `IGNORED` field rather than nonexistent MySQL `IS_VISIBLE`/`EXPRESSION` columns. The normalized `is_visible` flag means the index is not ignored by the optimizer; expressions are unavailable.
- Sequence-engine virtual tables, native sequence objects and system databases are excluded. System-versioned business tables are supported.
- Native column types retain unsigned modifiers, widths, precision/scale, ENUM and SET values. `TINYINT(1)` is not automatically classified as a semantic boolean. MariaDB's JSON alias remains the reported LONGTEXT type, with its `json_valid` check retained separately.
- Column order, nullability, default expressions, AUTO_INCREMENT, generated expressions, character sets/collations, primary keys, ordered foreign keys, unique/check constraints and indexes are retained.
- Nonempty table/column comments become source-managed descriptions. Omitted or empty comments do not clear prior descriptions, and stewardship takes precedence. Shared field ownership preserves display names, explicit domains, owners and manual lifecycle intent.
- View definitions are opt-in. Disabling collection stops fetching/refreshing them and retains prior definitions under the existing metadata contract. Definitions and foreign keys do not imply data-flow lineage; native lineage is unsupported.

Identity uses source-scoped, percent-encoded `mariadb://` qualified locators and deterministic hashes, separate from MySQL identities. Repeated unchanged scans reuse Assets and relationships. MariaDB dictionary metadata supplies no durable object UUID: renames cannot be linked reliably, and delete/recreate at an identical locator cannot be distinguished from continuity. Column names have the same limitation. Existing manual Assets are never adopted by name.

Missing detection follows the shared discovered-Asset lifecycle only after successful, uncancelled enumeration of eligible scopes. Existing history and human-maintained metadata remain governed by those rules. Enumeration is not a transactional source snapshot.

## Validation

Controlled tests cover dialect differences and MySQL regressions:

```bash
cd server
uv run pytest tests/connectors/mariadb/test_mariadb_connector.py tests/connectors/mysql/test_mysql_connector.py
```

Opt-in live tests read the supplied remote demo and persist into a newly created isolated MySQL test database. Configure the repository's MySQL test administrator and provide `MARIADB_E2E_USER` and `MARIADB_E2E_PASSWORD` through the environment; optionally set `MARIADB_E2E_HOST` and `MARIADB_E2E_PORT`. Never point resetting tests at the development application database.

```bash
uv run pytest tests/connectors/mariadb/test_mariadb_live_mysql.py
```

The browser test requires `MARIADB_E2E_LIVE=1`, those source environment variables, `MARKETPLACE_E2E_USERNAME`, `MARKETPLACE_E2E_PASSWORD`, and the development `E2E_BASE_URL`. Set `MARIADB_E2E_SOURCE_ID` to reuse an existing task-owned registration.

```bash
cd client
npx playwright test e2e/mariadb-live.spec.mjs
```

References: [MariaDB JSON semantics](https://mariadb.com/docs/server/reference/data-types/string-data-types/json), [ignored indexes](https://mariadb.com/resources/blog/ignored-indexes/), [SQLAlchemy MySQL/MariaDB driver support](https://docs.sqlalchemy.org/en/20/dialects/mysql.html).
