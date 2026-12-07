# Custom lineage

Custom lineage records explicit, directed data flow between Marketplace Assets, with explicit creation of missing tables during JSON import. Start from **Data assets → an asset → Lineage → Create custom lineage**. Both creation methods return to that asset's refreshed lineage graph after publishing.

## Build manually

Search existing technical metadata, add assets, and connect source to target using graph handles or the labeled selectors. Add an optional transformation description and remove pending relationships with their Remove controls. Click a node to inspect its registered metadata. Pan, zoom, or fit the graph. Create lineage validates and publishes the pending graph atomically; Cancel discards it. The existing relationship type controls allowed asset pairs and self-links. Marketplace has no persisted lineage draft lifecycle, so no draft action is offered.

## Upload and review

1. Choose or drop a `.json` file. Download JSON template supplies a Marketplace example. Nothing is written at this step.
2. Validate & Match shows exact matches, unresolved paths, structured issues and a directed preview. Search for permitted existing metadata and select a resolution explicitly. Mapping changes require revalidation. No missing asset is created automatically.
3. Review the name, description, resolved mappings, warnings, new relationships and reused relationships. Import stays disabled until blocking errors are resolved. The server independently validates again before committing.

The starting asset is available in the manual graph but is not automatically added to uploaded documents. Only declared and explicitly mapped assets enter an import's scope. Existing lineage metadata is never silently overwritten. An unchanged repeat import reuses existing directed relationships; incompatible explicit transformation or column metadata is a blocking conflict.

## Marketplace JSON contract 1.0

This is a Marketplace-specific contract, **not an OpenLineage document**. A future OpenLineage adapter can translate into the shared validation and publishing service.

```json
{
  "version": "1.0",
  "metadata": {
    "name": "Claims Analytics Lineage",
    "description": "Policy data flowing into claims analytics",
    "source": "manual",
    "externalReference": "CLAIMS-001"
  },
  "assets": [
    { "uri": "mysql://policy-db/insurance/policies", "type": "table" },
    { "uri": "mysql://analytics-db/staging/claims", "type": "table" },
    { "uri": "mysql://analytics-db/mart/claims", "type": "table" }
  ],
  "relations": [
    {
      "from": "mysql://policy-db/insurance/policies",
      "to": "mysql://analytics-db/staging/claims",
      "type": "data_flow",
      "transformation": {
        "type": "sql",
        "description": "Extract and normalize policy data"
      },
      "columnMappings": [{ "from": "policy_id", "to": "policy_id" }]
    },
    {
      "from": "mysql://analytics-db/staging/claims",
      "to": "mysql://analytics-db/mart/claims",
      "type": "data_flow",
      "transformation": {
        "type": "sql",
        "description": "Aggregate claims information"
      }
    }
  ]
}
```

`version`, `metadata.name`, `assets`, and `relations` are required. Each asset has a unique canonical `uri`; endpoints reference declared URIs. The initial URI adapter resolves MySQL tables. Other technical asset types remain available through manual selection, subject to the existing `data_flow` type constraints. Relationship type defaults to `data_flow`; unknown types and properties, wrong field types and unknown versions are rejected with field locations. Transformations and column mappings are optional. Mapped columns must exist as explicitly contained column Assets; missing column metadata blocks those mappings rather than pretending they were verified. Cycles in the proposed graph produce a warning because the current lineage model permits cycles. Duplicate relationships are warnings and are created once; contradictory duplicate metadata blocks publishing.

### Canonical MySQL identifiers

`mysql://{SourceSystem.code}/{database}/{table}` matches the existing MySQL connector's qualified names. Source `code` is stable; display names are not used for matching. Resolution compares source IDs, asset types, and exact qualified names in Python as well as filtering in SQL, avoiding MySQL's case-insensitive collation widening identity matches.

- Scheme is normalized to lowercase. Source codes, database, table, and column names retain case.
- Two nonempty object segments are required. A final segment is always the table, never a column.
- UTF-8 percent escapes are decoded strictly and re-encoded deterministically with uppercase hexadecimal. Unreserved characters remain unescaped. Encoded `/`, backslash, dot-only segments, malformed escapes and control characters are rejected.
- Empty segments, duplicate slashes, ports, credentials, queries (including an empty `?`) and fragments are rejected. Source codes use ASCII letters, numbers, dots, underscores and hyphens, beginning with a letter or number.
- Unsupported schemes are rejected by the parser registry. Parsing never connects to any URL.
- Rejected identifiers are not echoed in errors or previews, and transport validation omits rejected request values.

### Authorization and provenance

Signed-in human users retain existing catalogue read access. Administrators retain global lineage write authority. Data Custodian assignments reuse `user_application_domain_responsibility`; for lineage they apply to the assigned Application Domain and descendants. Every affected source and target must fall within the canonical `SourceSystem.application_domain_id` assignment. Inheritance is downward-only without a depth cap; Data Domain and owner metadata do not grant custody. Data-domain stewardship or editing one connected system does not grant cross-domain authority.

Administrators assign a source's Application Domain with `PUT /lineage/source-scopes/{source_id}` and `{"application_domain_id": 12}`. This compatibility endpoint updates the canonical `SourceSystem.application_domain_id`, just like the Source System editor. A null canonical Application Domain retains administrator-only writes, regardless of legacy `lineage_source_scope` rows or Data Domain sharing. Custodians are managed through the existing Application Domain custodian workflow. Search candidates are filtered to permitted sources before serialization. Supplied mapping IDs are checked independently.

The existing `asset_relationship` stores transformation metadata, verified mappings, origin (`manual` or `json_import`), import UUID, actor ID, schema version, content checksum, import name, description and external reference. Shared timestamps and change-audit receipts apply. Reuse preserves the original provenance and timestamps. Raw JSON and upload filenames are not retained. There is no separate lineage graph or import entity.

Imports lock source rows in stable order and read relationship identities using MySQL current reads. This covers sessions whose authentication read opened an older repeatable-read snapshot. The existing unique relationship constraint remains the final concurrency guard. Any failure rolls back the whole import.

## API

Paths below follow the existing server routing convention; the Vite client accesses them through `/api`.

| Method | Path                                | Purpose                                           |
| ------ | ----------------------------------- | ------------------------------------------------- |
| GET    | `/lineage/import/limits`            | Current size and graph limits                     |
| GET    | `/lineage/import/template`          | Download example JSON                             |
| POST   | `/lineage/import/validate`          | Read-only plan and resolution report              |
| POST   | `/lineage/import`                   | Revalidate and atomically publish                 |
| POST   | `/lineage/manual/validate`          | Plan an internal-ID manual graph                  |
| POST   | `/lineage/manual`                   | Publish a manual graph through the shared service |
| GET    | `/lineage/assets?search=claims`     | Bounded, permission-filtered asset picker         |
| GET    | `/assets/{id}/lineage/write-access` | Creation entry-point permission                   |
| PUT    | `/lineage/source-scopes/{id}`       | Administrator source-domain assignment            |
| GET    | `/assets/{id}/lineage`              | Existing refreshed visualization contract         |

Upload requests contain `content` (JSON text), optional `mappings` (URI → explicitly selected internal ID), optional `filename`, and `origin`. Internal IDs are resolution choices in the API envelope, not fields in the external JSON contract. Manual requests contain `name`, `description`, `asset_ids` and directed `relations` with `source_asset_id`, `target_asset_id` and optional transformation.

Validation returns `valid`, `summary`, `issues`, `resolutions`, and a safe parsed `document` for preview. Each issue includes `severity`, stable `code`, field `path`, and user-facing `message`. Publishing an invalid plan returns HTTP 422 with that report; storage identity conflicts return 409. Oversized wire requests return 413. Authentication retains the normal 401 behavior. Limits are enforced again during publishing.

Defaults: 2,000,000 UTF-8 content bytes, 500 assets, 1,000 relationships and 1,000 total column mappings. Operators can reduce graph bounds with `LINEAGE_IMPORT_MAX_BYTES`, `LINEAGE_IMPORT_MAX_ASSETS`, `LINEAGE_IMPORT_MAX_RELATIONS`, and `LINEAGE_IMPORT_MAX_COLUMN_MAPPINGS`. Hard schema bounds remain in force. The frontend obtains actual limits from the server.

## Schema and development validation

Migration `0061_custom_lineage_scope` adds source-scope assignments and the initial grant table. After the shared Application Domain responsibility migration `0062`, `0063_reuse_domain_custodians` preserves any initial grants in the shared responsibility table and removes that temporary grant table. Existing asset and relationship tables are unchanged.

Generate TypeScript contracts from the running API with `cd client && npm run generate:custom-lineage-types`. The existing generator also accepts `OPENAPI_SCHEMA_PATH` for a saved FastAPI schema.

The real-browser walkthrough requires existing development administrator access and adds labeled representative catalogue metadata without resetting data:

```bash
cd server
uv run python -m scripts.prepare_custom_lineage_demo
uv run uvicorn app.main:app --reload --reload-dir app
```

In another terminal start `cd client && npm run dev`. Then run:

```bash
cd client
LINEAGE_DEMO_SESSION=/tmp/marketplace-lineage-session.json npm run test:e2e -- e2e/custom-lineage.spec.mjs
```

The private temporary session fixture must never be committed. Set `E2E_BASE_URL` for a different Vite port; the repository's `MARKETPLACE_BROWSER_CDP` option can reuse an installed browser. Actual application screenshots are saved under `docs/design/lineage/`.

See the [implementation validation report](custom-lineage-validation.md) for exact commands, results, actual screenshots and remaining scope limits.

## Create missing assets during import

A Data Custodian can connect existing assets only when every endpoint belongs to a Source system in an assigned Application domain or descendant domain. Creating an asset does not bypass this rule: its canonical qualified path must identify an existing, active, authorized MySQL Source system by its stable code. For example, `mysql://policy-db/insurance/policies` references the Source system registered with code `policy-db`; its readable name is shown beside the creation choice. Source systems themselves are never created by lineage import.

After validation, expand **Resolve asset mappings** and choose **Create during import** for each eligible missing table, or select existing metadata. Revalidate before review. Review lists the assets to create and their source system names. Validation is read-only. The publish endpoint independently rechecks permissions, identity, active source, type constraints and column metadata, then creates assets through the existing Asset creation service without an intermediate commit. A failure rolls back both assets and relationships. Reimports reuse existing qualified identities.

The import request envelope adds `create_assets`, a list of explicitly approved document URI spellings (default empty). The external version 1.0 JSON document is unchanged and still carries no internal IDs. Response resolutions add `can_create` and `source_system_name`, and may have status `Create on import`; the summary adds `assets_created`. Planned creations are excluded from unresolved counts. Unknown source systems, unsupported types, conflicting mapping/creation choices, undeclared creation paths and unavailable column metadata remain blocking. Creation never infers or creates columns. No migration is required.

Real browser validation for this flow uses `cd server && uv run python -m scripts.prepare_lineage_creation_demo`, then sets `LINEAGE_CREATION_SESSION=/tmp/marketplace-lineage-creation-session.json` when running `client/e2e/custom-lineage.spec.mjs`. The script adds dedicated development sources, a domain, a custodian and one existing table; it does not change anyone’s existing source assignments.
