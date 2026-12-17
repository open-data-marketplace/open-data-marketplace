# Data Product seed publication

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

Published seed Products use the application's generation, ODPS validation and
atomic publication services. No seed writes a Published row or a release directly,
attaches placeholder YAML, or bypasses publication validation.

The reference and domain Product seeds load curated examples without scheduling
advisory AI reviews. Ordinary Product submissions still use the configured review
queue. Seeded releases go through the full publication checks.

## Seed paths

| Path | Publication behavior |
| --- | --- |
| `scripts.seed_reference_data` → `scripts.seed_data_products` | A successful real source scan precedes allocation. The phase seeds domain DAP registrations and 47 distinct synthetic table Assets in dedicated reference catalogues. All 15 Products reserve only outputs whose Source System Data Domain matches the Product domain; domainless real scan Assets are not outputs. The first six Products are published using the ordinary steward save/generation service in the Product-phase transaction. Other examples remain Design, Build or Retired without releases. |
| `scripts.seed_domain_data_products` | Forty-four Products with explicit domain-aligned DAP tables. Twenty-five are published through the steward save and generation service after linking outputs. Eleven remain Build and eight remain Design. A rerun preserves existing statuses and validates the immutable definition and membership of any published Product. |
| `scripts.prepare_product_publication_ui` | Generated steward publications, submitted programmatic YAML, an unpublished Build Product, shared v1/v2 table outputs, and initial/patch/minor/major history. Columns remain table children, never direct Product memberships. |
| `scripts.ui_product_fixtures` | Shared by comment, tag and business-value walkthroughs. Creates working Products and publishes requested Published examples through application services with synthetic schema outputs and eligible ownership. |

Publication requires an active eligible Owner, existing Domain and environment,
an explicit Family/predecessor when applicable, exact Qualified Names and the
schema evidence required for the selected outputs. Seeded Products link only to
tables; column discovery metadata remains available through each table's physical
children. Unrelated Products never reuse the same table; successor majors of the
same Product Family may share it. Insufficient tables or missing prerequisites
fail rather than falling back to non-table Assets or relaxing application validation.

The publication walkthrough generates its programmatic document through the
application's declaration preview, assigns an independent Family identity and
submits the resulting YAML through programmatic draft/publication. It preserves
submitted comments and CRLF exactly. Its recorded script and execution identifier
describe actual seed execution, not a Databricks run, repository commit or human
approval. All walkthrough accounts and ownership acknowledgements are synthetic.
Generation of the unpublished example's preview persists no formal declaration
and claims no Assets for that example.

## Reruns and conflicts

Reference and domain seeds retain their existing stable marker/name conventions.
Published reruns compare the expected definition and explicit membership with the
current immutable version and revalidate its declaration through the application.
They do not publish another release, increment a version, overwrite YAML or
downgrade status. A changed immutable definition fails for operator review.

The publication walkthrough reuses its private manifest. Reuse checks accounts,
current versions, the complete manifested release history and valid publication
dependencies. Missing/changed evidence fails; no record is silently recreated,
deleted or overwritten. Older manifests without current-version evidence fail
clearly. Choose a new private manifest to create independent examples, rather than
altering the earlier immutable Family.

Do not reset an existing database to resolve a conflict automatically. Provision
a fresh disposable schema or explicitly authorize the repository's development
reset/reseed workflow after reviewing and backing up existing data.
