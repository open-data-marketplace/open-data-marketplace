# PostgreSQL installation baseline

This is a fresh-installation PostgreSQL 16+ baseline, not a MySQL data-transfer
or revision-adoption procedure. The `pg_` revision identities deliberately differ
from the previous MySQL baseline. Never stamp an existing MySQL installation with
these revision IDs.

The first five revisions include Domain contribution groups and application-wide
experience settings. Use this baseline for **fresh installations**. Databases
retaining data need a separately reviewed transition with the original artifact,
schema and reference-data reconciliation, even when their ledger already says
`pg_0005_reference_data`.
Do not stamp, downgrade or reset a retained database to adopt this history.

API startup and `python -m scripts.release_preflight` read the ledger and check
for the expected nullable columns for Asset retirement, Filter Group domain
scope and user start-page preferences, plus the required application and Domain
experience columns in the same catalogue schema. These read-only checks also
reject obsolete catalogue tables and can detect an older schema even when the
ledger matches.

| Revision | Responsibility |
| --- | --- |
| `pg_0001_core_schema` | ICU collations, search/timestamp helpers, trusted extensions, 72 native enums and 19 identity/access/installation tables. |
| `pg_0002_catalogue_schema` | Catalogue and operational tables for scanning, staging, comparison, telemetry, Asset history, references, relationship criticality and Filter Groups. |
| `pg_0003_relationship_constraints` | Foreign keys and additional search, scanning and Filter Group access paths after every table exists. |
| `pg_0004_database_protections` | Guard functions and triggers for frozen input, readiness invalidation, history immutability and release review. |
| `pg_0005_reference_data` | 81 installation records, including text-backed Column native types and the default-enabled application experience singleton, plus synchronization of eight owned sequences. No users or demo catalogue. |
| `pg_0006_product_data_format` | Adds the constrained `data_product.data_format` column. Existing products default to `structured`. |
| `pg_0006_application_permissions` | Preserves legacy application Asset-read grants on its existing branch from `pg_0005_reference_data`. |
| `pg_0007_source_tag_assignments` | Adds exact-case tag name comparison and source-owned assignment values. Existing manually managed links retain their IDs. |
| `pg_0008_canonical_tag_names` | Consolidates Tag case variants into canonical lowercase names while preserving links. |
| `pg_0009_merge_application_access` | Joins both retained migration branches under one head without changing their revision IDs. |
| `pg_0010_agent_term_authorship` | Records the independent agent that created a Business Term draft while retaining existing authors. |
| `pg_0011_agent_term_publication` | Records the independent agent that published a Business Term revision while retaining existing publishers. |

Definitions are frozen SQL and never import runtime ORM models. Alembic's
environment imports model metadata only for future autogeneration. JSON storage
is JSONB; enums are PostgreSQL named types; booleans are native booleans.
Generated columns are stored, as required by PostgreSQL 16.

## New installation

Create an empty UTF8 PostgreSQL 16+ database with a database-owning migration
role. PostgreSQL must provide ICU, PL/pgSQL and the trusted `unaccent` and `pg_trgm` extensions.
The migration installs both extensions explicitly in `public`; it does not install
extensions in disposable test schemas. No superuser or `CREATEDB` capability is
required to migrate an existing database owned by the migration role.

Configure the PostgreSQL connection, then run from `server/`:

```bash
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
```

The first revision refuses existing application tables, views or materialized
views in the selected current schema. DDL and revision bookkeeping are
transactional: failed migrations roll back rather than leaving a partially
installed revision. Repeating `upgrade head` is a no-op. Offline SQL is available
for review with `uv run --no-sync alembic upgrade head --sql`; online migration
performs the required empty-schema checks.

Tests can supply an explicitly owned connection with a unique schema first in
`search_path`; revision bookkeeping, enums, collations, helpers and tables stay
in that schema. They must not reset `public`, demo data, or another test's schema.

## Text and timestamp contracts

* `marketplace_ai_ci`: nondeterministic ICU `und-u-ks-level1`, for default
  case/accent-insensitive text.
* `marketplace_as_ci`: nondeterministic ICU `und-u-ks-level2`, for
  case-insensitive, accent-sensitive comments/tags.
* `C`: deterministic exact identifiers and classification definitions.
* `marketplace_search_key(text)`: immutable, strict Unicode lower/unaccent
  helper using the explicitly qualified `public.unaccent` dictionary.
  PostgreSQL derives a function call's output collation from the caller: pattern
  expressions must explicitly apply `COLLATE "C"` to the function result.
  Regular expressions and semantic-version splitting also use `C`.

All timestamps preserve the UTC-naive Python contract (`timestamp without time
zone`). The final schema preserves 135 `zzz_touch_updated_at` triggers across
146 application tables, ordered after invariant guards. The two experience
settings tables retain their application-managed timestamp updates.
The timestamp trigger refreshes omitted/unchanged `updated_at` on real
changes, including raw SQL, but leaves no-op updates and explicitly different
timestamps unchanged. Stored generated columns are excluded from change
detection because PostgreSQL has not calculated their new values in a BEFORE
trigger. JSONB comparison keeps case-only business changes visible despite
nondeterministic text equality.

Operations intentionally retaining a business timestamp must set the
transaction-local `marketplace.preserve_updated_at` setting to `on` and restore
its previous value immediately after their narrowly scoped flush. A self
assignment (`updated_at=updated_at`) alone cannot tell a row trigger that the
timestamp was deliberately preserved.

Invariant rejections retain their original SQLSTATEs, including `P0001` and `23514`. Numeric trigger prefixes preserve
the original per-table/event execution order. The published scan-policy delete
guard explicitly recognizes PostgreSQL's source-system FK cascade, which fires
child triggers unlike MySQL; direct published-policy deletion remains forbidden.

## Structural comparison

The read-only comparator checks PostgreSQL database/schema attributes, tables,
columns/defaults/generated columns, constraints, indexes, named enums, ICU
collations, functions, trigger definitions/enabled states, sequence definitions
and ownership, policies, rules, extensions and text-search dictionaries.
It excludes application data, sequence positions, statistics and internal OIDs.
It reports physical column numbers. Gaps from dropped columns in historical
revisions disappear on fresh creation.
Compare visible column order separately before classifying such differences;
do not ignore changed column definitions. Normalized `pg_dump --schema-only`
must retain equivalent application object definitions.
It is not a MySQL-to-PostgreSQL schema comparator.

```bash
uv run --no-sync python -m scripts.compare_database_schemas \
  --source marketplace_reference --target marketplace

# Independent schemas in a pre-existing, isolated test database are supported.
uv run --no-sync python -m scripts.compare_database_schemas \
  --source marketplace_test --source-schema baseline_a \
  --target marketplace_test --target-schema baseline_b
```

Differences produce a nonzero exit status. Add `--report ../test-results/schema-comparison.json` for a
JSON report. Matching structure is not permission to stamp an unrelated or
populated installation with this fresh-only baseline.

## Future changes and reversal

`pg_0006_application_permissions` preserves every stored application grant and
adds independent `asset_read` authority only to application identities that
already carried `data_product_get`. Other new capabilities remain disabled;
agent identities, credentials and IDs are unchanged. Its downgrade refuses
retained application identities rather than reinterpreting their permissions.

`pg_0009_merge_application_access` joins that independently applied permission
revision with the Product format and Tag migration chain ending at
`pg_0008_canonical_tag_names`. It changes no data or schema itself. Upgrading
either retained branch to `head` applies the other branch and records one shared
head without renaming or rewriting an applied revision.

The merge is followed by `pg_0010_agent_term_authorship` and
`pg_0011_agent_term_publication`. These preserve the agent that authored or
published a Business Term revision. Both downgrades require an online check.
Each refuses to drop its attribution column while any retained revision uses
it, including superseded revisions.

Before adding a feature revision, run `uv run --no-sync alembic heads` from
`server/` and use the single reported head as its parent. If there are multiple
heads, resolve the branch history first. Do not edit an already installed
baseline or restore the removed MySQL history.

Upgrading a compatible PostgreSQL catalogue from `pg_0005_reference_data` adds
the product format column in place. Downgrade is blocked once the catalogue
contains any unstructured products, because dropping the column would lose their
format discriminator.

Fresh creation omits the former development-group reset and its deleted grant
tables. No business rows exist to backfill or reset. Filter Groups and their
partial uniqueness indexes are created directly under their final names.
The unbound legacy scope-reservation guard function is retained for exact
structural parity with the original chain; its retired grant table/trigger is
not recreated.

Every baseline downgrade checks for retained business rows before removing
reference data, relationships, guards or tables. Offline downgrade is refused
because it cannot perform that safety check. Round trips are supported only in
empty disposable catalogues. Shared trusted extensions remain installed when a
schema is downgraded so other schemas cannot lose their dictionaries.
