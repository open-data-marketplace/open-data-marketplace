# Demo Asset descriptions

The existing `server/scripts/seed_unity_catalog_demo.py` remains the entry point.
Its checked-in `SCHEMAS` and column definitions determine all targets: one
catalog, three schemas, 25 tables and 324 columns (353 Assets). No database
contents are used to design or select the dataset. The separate lineage seed
still runs afterward; no new entities or relationships are required for descriptions.

`reference_asset_descriptions.py` supplies explicit business meanings for the
existing fields and table purposes. A stable digest of each qualified seed name
selects additional layer and governance context. The resulting descriptions
range from 55 to 655 characters, with approximately 20% short, 50% medium,
25% long and 5% very long values. There is no runtime randomness or LLM dependency.

## Local demo execution

From `server/`, with the existing development configuration and migrations applied:

```bash
uv run python -m scripts.seed_unity_catalog_demo --database-name marketplace --confirm
```

The CLI rejects production and requires the exact configured database name.
The complete demo runner also passes `--data-domain Customer` to admit the sample
connection to that existing Data Domain before later governance phases. Independent
metadata imports retain their existing scope when this option is omitted; an
explicitly selected Domain cannot replace different existing connection ownership.
The existing seed transaction and source identity helpers are reused. Only
missing or whitespace-only descriptions are filled. Nonblank descriptions,
Asset identities, containment relationships and unrelated metadata are retained.
Existing seed behavior for structural metadata and demo Tag assignments is unchanged.

The configured development run filled 324 previously undescribed columns and
preserved 29 catalog/schema/table descriptions. A second run filled zero and
preserved all 353 descriptions. Coverage is complete across all four Asset types.

## Optional connected Unity Catalog phase

Configure the existing `databricks_customer_analytics` source connection in
Marketplace, using its encrypted credentials and a **demo** Unity Catalog
workspace. The source must be active, of the expected connector type and have
`environment=demo`. Then supply a SQL warehouse that the connection's identity
may use to update comments:

```bash
uv run python -m scripts.seed_unity_catalog_demo --database-name marketplace --confirm \
  --unity-catalog-warehouse-id YOUR_DEMO_WAREHOUSE_ID
```

This phase reads only the declared demo catalog hierarchy and fills blank
comments using the existing connector transport. It uses Databricks
[SQL statement execution](https://docs.databricks.com/api/statement-execution/v1/execute-statement)
and supported [comment operations](https://docs.databricks.com/aws/en/comments),
including `ALTER TABLE ... ALTER COLUMN ... COMMENT`. Existing remote comments
are preserved and become authoritative inputs when filling missing local text.
Existing local text remains preserved; differences from verified source comments
are counted for steward review rather than silently overwritten.

No remote catalog, schema, table or column is created. Comments are the only
remote metadata changed. Remote SQL operations are individually committed;
partial progress is reported and safe to rerun. Timeouts request cancellation.
Missing objects, credentials or connectivity are reported explicitly, and an
incomplete remote phase prevents the subsequent local phase from inventing
conflicting descriptions. Normal synchronization remains unchanged and continues
to preserve locally maintained descriptions.

The configured demo currently has no Unity Catalog connection or warehouse.
Consequently zero remote updates were executed; live cross-system validation
remains blocked until these are configured. Remote API behavior, preservation,
idempotency and SQL escaping are covered using isolated connector fixtures.

## UI and regression checks

The shared `DescriptionPreview` offers three-line previews with native,
keyboard-accessible expansion. Asset overview, column listings, source browsing
and Asset search rows reuse it; detail descriptions remain complete. Tables
allocate more space to descriptions and constrain horizontal scrolling to their
own containers. Descriptions are always rendered as text.

Backend tests cover source-defined coverage, length distribution, seed reruns,
curated metadata preservation, remote comments and source/local differences.
MySQL integration tests use a disposable database, independently of the demo.
`client/e2e/asset-descriptions.spec.mjs` uses an existing development session and
source-defined Asset identities supplied in a temporary, uncommitted fixture
through `MARKETPLACE_ASSET_DESCRIPTION_FIXTURE`. It verifies real API text,
keyboard expansion, detail/navigation/search rendering and page overflow at
1440×900, 1280×800 and 768×1024. Screenshots are under
`docs/design/implemented/asset-descriptions/`.
