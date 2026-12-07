# Demo Tags and assignments

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

## Existing seed architecture

The checked-in seeds are the source of demo identities and relationships. No
existing database contents were inspected to design these mappings. Validation
originally used a newly initialized, separate MySQL 8.4 instance and rollback fixtures.

- `seed_default_metamodel.py` restores missing technical definitions. Migrations
  already install these defaults; it creates no catalogue instances.
- `seed_reference_data.py` and `reference_catalog.py` create ten Data Domains,
  sixty fictional Users, twenty-five Glossaries and two hundred Business Terms.
  `reference_use_cases.py` adds forty Use Cases with vocabulary links and benefits.
  Owners, Lead Stewards and Stewards use existing exact-domain responsibilities.
- The same reference CLI then calls `seed_data_products.py`, scanning the explicitly
  configured Source System and creating fifteen Products from
  `reference_data_products.py`. Vocabulary is an earlier committed transaction;
  Product composition and its links have a separate atomic transaction.
- `seed_unity_catalog_demo.py` independently declares a fictional Customer Analytics
  Source System, one catalogue, three schemas, twenty-five tables and 324 columns:
  353 Assets. It creates no live connection, credentials or Application Domains.
  `seed_unity_catalog_demo_lineage.py` requires those Assets before adding Data Flow.
- `dev_fixtures.py`, `international_domain_fixtures.py`, `preview_business_values.py`
  and `prepare_*_ui.py` are separate feature/test walkthroughs. They are not the
  authoritative reference catalogue and are unchanged. The International-only
  fixture conflicts with reference catalogue ownership, as already documented.

The ten Data Domains are Customer, Finance, Human Resources, Information Technology,
Reinsurance, Risk, Banking, Life & Pensions, Non-Life and International. Main seed
scripts define no Application Domain hierarchy, so Tags add no invented custody,
Source System association, permission or domain-specific catalogue.

## Integration and execution order

Two new modules keep classification definitions separate from persistence:

- `server/scripts/reference_tags.py`: eighteen global definitions, named semantic
  selections, source-derived Asset paths and source-only consistency checks.
- `server/scripts/seed_tags.py`: targeted natural-key resolution and insert-only
  persistence using the existing Tag repositories and central entity registry.

Existing commands remain authoritative:

```bash
cd server
uv run alembic upgrade head
uv run python -m scripts.seed_reference_data \
  --development-database YOUR_DEMO_DATABASE \
  --source-system-code YOUR_CONFIGURED_DEMO_SOURCE --confirm
uv run python -m scripts.seed_unity_catalog_demo \
  --database-name YOUR_DEMO_DATABASE --confirm
# Optional: only after the Unity Catalog metadata exists.
uv run python -m scripts.seed_unity_catalog_demo_lineage \
  --database-name YOUR_DEMO_DATABASE --confirm
```

Arguments acknowledge the configured development database; they do not select it.
Never run demo seeds against production. See [installation](installation.md) for
configuring the scanned demo source before running the reference CLI.

The reference CLI runs vocabulary/people/Use Cases, then scanning, then Product
composition. Its final Product phase now adds business Tag assignments before the
same transaction commits. Unity Catalog adds Asset Tag assignments only after all
its declared Assets exist, within its existing transaction. Either branch may run
first: both reuse the same global definitions, and neither requires the other.
Lineage remains optional and independent of Tag assignment.

The Product phase may scan arbitrary configured demo sources. Those discovered
Assets are deliberately not classified by this change: they are not definitions
in the seed scripts. Asset Tag mappings apply only to the declared synthetic
Unity Catalog Source System code and qualified paths. This avoids deriving a demo
classification from an operator's live inventory.

## Global vocabulary

| Tag | Slug | Color |
| --- | --- | --- |
| GDPR | gdpr | `#dce1ff` |
| Personal Data | personal-data | `#dceee3` |
| Sensitive Data | sensitive-data | `#f6dce5` |
| Critical Data | critical-data | `#fadbd9` |
| AI Ready | ai-ready | `#e9dcfa` |
| Machine Learning | machine-learning | `#e0dcf7` |
| Customer Analytics | customer-analytics | `#d2eee7` |
| Regulatory Reporting | regulatory-reporting | `#f4e6cb` |
| Data Quality | data-quality | `#cdeef4` |
| Master Data | master-data | `#d9e5f4` |
| Reference Data | reference-data | `#ece8e2` |
| Finance | finance | `#fff0c2` |
| Risk Management | risk-management | `#f0dfce` |
| Operational Reporting | operational-reporting | `#dbe9d0` |
| Real-Time | real-time | `#d4edef` |
| Legacy | legacy | `#e3e3ea` |
| Under Review | under-review | `#f8e5cc` |
| Data Integration | data-integration | `#dae9f2` |

Descriptions explain the business meaning in `reference_tags.py`; Pydantic and
shared ORM normalization validate them. Pastel backgrounds have at least 4.5:1
contrast with dark text. Real-Time, Legacy and Under Review remain unused because
the seed definitions establish none of these conditions.

## Deterministic distribution

These are baseline counts for the declared seed entities, excluding any additional
manual assignments. They are computed from source definitions, not a database dump.

| Type | Seed entities | Tagged | Tagged proportion | Assignments | Untagged | Untagged proportion |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Data Products | 15 | 9 | 60% | 22 | 6 | 40% |
| Use Cases | 40 | 20 | 50% | 42 | 20 | 50% |
| Data Assets | 353 | 114 | 32.3% | 176 | 239 | 67.7% |
| Glossaries | 25 | 10 | 40% | 18 | 15 | 60% |
| Business Terms | 200 | 90 | 45% | 112 | 110 | 55% |
| Total | 633 | 243 | 38.4% | 370 | 390 | 61.6% |

Most tagged entities have one to three Tags. The Customer Profile Product has four,
and the curated silver customer table has five. Customer/consent classifications
connect all five types through GDPR. Finance and risk selections connect relevant
Products, scenarios and vocabulary; predictive risk and fraud scenarios share AI
Ready and Machine Learning. Calendar columns are Reference Data. Asset selection
is eight named tables and their 106 declared columns, with extra personal/consent
classification on explicitly identified fields. Other Assets remain untagged.

## Preservation and failure behavior

The persistence helper joins the caller's transaction and never commits, deletes
or resets records. It resolves Data Domain names from existing definitions;
Products and Use Cases by Domain/name; Glossaries by Domain/name; Terms by
Domain/Glossary/current non-archived name; Assets by Source System code and the
connector's qualified-name helper. It never assumes generated numeric IDs.
All selected targets are resolved before staging Tag rows. Missing or ambiguous
identities fail with the type, scope and natural key, rather than silently skipping.
Source-only checks also reject stale mapping names or invalid vocabulary.

Global definitions are reused by case-insensitive name or normalized slug. If these
identify two different records, the phase aborts without changing either. Existing
names, slugs, descriptions, colors and active state are preserved. Missing links
are inserted only when the Tag is active; existing inactive assignments remain.
An inactive definition needing a new link fails clearly and must be activated
explicitly by its administrator. Existing extra/manual assignments are untouched.
Seed links use nullable `assigned_by` rather than pretending a fictional User
performed an authorized API operation. Tags grant no entity access or edit rights.

Unique database constraints remain the final protection against duplicate labels
and `(tag_id, entity_type, entity_id)` links. Sequential reruns preserve Tag and
assignment IDs, attribution and metadata. A concurrent uniqueness failure rolls
back the owning phase and can be retried; seed scripts do not overwrite conflicts.
A Tag failure rolls back the complete technical or Product phase. Earlier committed
reference vocabulary remains intact under the established multi-phase workflow.
No schema migration, model change, frontend change or new permission framework is
needed.

## Critical Data Element assignments

`reference_tags.CDE_TAGS` declares twenty named domain CDE selections from
`reference_cdes.designations()`: two per existing Data Domain, with 1–3 relevant
global Tags each (43 assignments). No current database inventory was consulted.
The 48-designation plan leaves 28 untagged (58.3%); without an explicit enterprise
administrator, the normal 40-domain-designation seed leaves 20 untagged (50%).
Enterprise examples are intentionally untagged by this plan. No inheritance or
domain-specific vocabulary is introduced.

`seed_critical_data_elements.seed_cdes` calls the existing `seed_tags` after its
CDE writes, in the same caller-owned transaction. The reference CLI and standalone
CDE CLI both report newly created CDE Tag assignments. Product and Asset Tag phases
keep their existing dependencies and counts; they do not require CDEs. Overall,
all six entity types have 413 planned assignments when all existing phases run.

CDE lookup uses the declared Term name, Glossary name, Data Domain name and exact
(non-enterprise) designation scope. It assumes no generated IDs. Preflight fails
clearly for missing or ambiguous references. Existing Tag definitions and links
are preserved, including user descriptions/colors and manual assignments; a
second seed execution adds zero links. New links to a manually retired selected
CDE fail explicitly rather than bypassing the lifecycle; existing links remain.
Any failure rolls back the entire CDE and Tag phase together. Apply Alembic head
(including `0070_cde_tag_assignments`) before running the existing CDE seed commands.
