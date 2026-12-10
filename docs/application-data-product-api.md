# External application Data Product API

These endpoints accept an enabled **external application bearer token**, not a
human session or external-agent token. All reads and writes are restricted to the
application's assigned Data Domain. They reuse the existing publication policy.
The existing publication endpoints remain available with their explicit identity
and publication contracts. They cannot bypass a new major's UI ownership task:
application callers must stage a new major through the path-based API first.

Select the required operations in Settings → External apps. Product reads use
`data_product_get`; draft creation uses `data_product_create_publication_draft`
and its supporting grants; validation uses `data_product_validate_publication`;
publication uses `data_product_publish` and its supporting grants. New
registrations have no API permissions. A draft-only application's ownership task
records acknowledgement without publishing; publishing must be separately
authorized. The full publishing flow below assumes publication permission was
selected when the request was staged.

## Endpoints

To find table Qualified Names or check which Assets are already allocated before
publishing, use [application Asset discovery](application-asset-discovery.md).
It includes compact direct Product usage in list results, independently of
Product discovery and scan execution.

| Method and path | Contract |
| --- | --- |
| `GET /application/data-products?offset=0&limit=50` | Discover all currently Published major entries in the token's Data Domain. Returns `domain_id`, `items`, `total`, `offset`, `limit`. Items include identity, display metadata, domain, owner and acknowledgement, **not Assets or YAML**. Limit is 1–100. |
| `GET /application/data-products/{id}` | Read one entry, including explicit Asset memberships, `ownership_acknowledged`, Marketplace `status`, `current_published_version`, `current_release`, and live `compatibility_status`/`compatibility` scan evidence. Available for pending drafts as well as published entries in the domain. Missing and foreign-domain entries return 404. |
| `POST /application/data-products` | Stage an independent 1.0.0 family. Requires `Idempotency-Key` and `confirmed: true`. Returns **202**, a success/progress message and `data_product` containing the new numeric ID; it does not claim publication. |
| `POST /application/data-products/{id}/validate` | Validate a path-based declaration without publishing or creating a draft. Returns shared compatibility/approval evidence and an optional optimistic `expected_revision`. A new major requires fresh UI acknowledgement. |
| `PUT /application/data-products/{id}` | Publish a patch/minor increment of an acknowledged entry (**200**), or stage its immediate next major with a new numeric entry ID and ownership task (**202**). Identical pending requests return the existing draft. |

`name` is a nonunique display label. Numeric `id` identifies one Product entry;
`family_public_id` is the UUID shared by its successive majors. The server
generates the UUID on POST and resolves it from the path on PUT. **Omit ODPS
`id` from both declarations**; an explicitly supplied ID is rejected, even when
it matches. Never infer identity from a name.

The list also accepts `search` (up to 255 characters) for literal, case- and
accent-insensitive substrings in the Product name or description. Whitespace is
trimmed. Search filters the published population before totals and pagination;
it does not include pending drafts or change publication permissions.

See [catalogue reads and responsibility lookup](application-catalogue-read-api.md)
for public Glossaries, published Terms and domain roleholders. The responsibility
roster does not establish whether a person can accept Product ownership.

## Declare and stage the first major

Use the [ID-free application example](design/publishing-examples-odcs/publish-application-data-product.yaml).
Replace the domain name, owner and table Qualified Name with actual catalog
identities. Send either a JSON declaration object or the full YAML as a string:

```http
POST /application/data-products
Authorization: Bearer <application-token>
Idempotency-Key: pipeline-product-creation-2026-001
Content-Type: application/json

{
  "declaration": "<complete ID-free YAML as a JSON string>",
  "confirmed": true
}
```

The response includes:

```json
{
  "message": "This major is awaiting UI ownership acknowledgement...",
  "outcome": "ownership_pending",
  "data_product": {
    "id": 123,
    "family_public_id": "<server-generated UUID>",
    "major_version": 1,
    "status": "build",
    "ownership_acknowledged": false,
    "current_published_version": null,
    "current_release": null,
    "assets": []
  },
  "release_id": null,
  "published_version": null,
  "created_new_major": false
}
```

This abbreviated example omits other returned metadata, nested ownership
details and actual selected Assets; the real response contains them.

The required key is nonblank, at most 128 characters and scoped to the
application registration, not a particular token. Retry the original declaration
with the same key after a timeout; JSON key order and YAML formatting do not
change its identity. The durable receipt and draft commit atomically.
Different content under a consumed key returns 409. A deleted draft leaves a
consumed-key tombstone (410); use a new key for another independent Product.
After publication, the original POST retry returns 200 with outcome `existing`
and the original Product's current details. A new key means a new independent
family; it does not permit borrowing another family's Assets.

## Owner accepts in the UI; engineering polls

For **each major's first release**, the proposed owner must sign in to
Marketplace, open **My tasks**, and acknowledge responsibility with their
motivation. This is required even if they already acknowledged the predecessor
and remain its owner. An application or another human cannot accept for them.

For drafts staged through these application endpoints with publication authority, UI acceptance
**automatically publishes the staged declaration**: acknowledgement, completed
ownership task, Published status, immutable release and stored YAML commit
together. Engineering does **not** send a second PUT to finish publication.
Catalog and publication rules are revalidated at acceptance; a failure is
reported in the UI and leaves the task and draft pending, with no release.
Application disablement, deletion, domain reassignment or revoked publication
capability prevents deferred publication. Token rotation does not discard an
already staged application request.

A draft-only application records ownership acknowledgement while the Product
remains in Build with no release. Grant publication separately and call
`PUT /application/data-products/{id}` to publish its acknowledged declaration.
Adding a grant alone does not publish an already acknowledged draft.

Poll `GET /application/data-products/123`. Completion is visible as:

- `ownership_acknowledged: true`;
- `status: published`;
- `current_published_version: 1.0.0`;
- `current_release` containing the release `id`, `version`, `created_at` and
  immutable `declaration_yaml`.

The domain discovery endpoint excludes pending entries. Poll their returned IDs
directly until their first release is published. Detail reports missing stored
release/YAML evidence as an error rather than synthesizing an artifact.

## Read current source compatibility

Poll the same `GET /application/data-products/{id}` endpoint after an authorized
catalog scan completes. `status` is the publication lifecycle; the separate
`compatibility_status` is `not_assessed`, `compatible`, `broken`, or `unknown`.
A Product can remain `published` at `1.2.0` while `compatibility_status` is `broken`.

The required `compatibility` object identifies the current published baseline
(`data_product_id`, `version`), its current `status`, `checked_at`, and `sources`.
Each source contains `source_system_id`, `scan_run_id`, `status`, `created_at`,
`findings`, and `warnings`. For example, a table rename can produce this finding:

```json
{
  "code": "PHYSICAL_MAPPING_CHANGED",
  "path": "/elements/output/qualified_name",
  "category": "breaking",
  "scope": "product_interface",
  "before": "unity_catalog://source/banking_data/schema/accounts",
  "after": "unity_catalog://source/banking_data/schema/accounts_renamed"
}
```

Findings explain the cause using a stable code, affected contract path, and
before/after values. Warnings explain incomplete evidence. Only the latest
assessment for each source of the **current release** is returned; findings from
earlier releases are not substituted. Pending drafts have no release evidence:
`compatibility.version` is null and `compatibility.sources` is empty.

This is a read-only projection of assessments saved by completed Source System
scans. Reading the endpoint does not run a compatibility check, revise a Product,
or change its published version, YAML, baseline, or business timestamp. A later
complete scan can report recovery as `compatible`, without a new release.
Product and explicit Asset membership domain checks apply before any findings
are exposed. Overview responses remain compact; the separate human-only live
compatibility/drift endpoints retain their authentication boundaries.
Unstructured products retain the `not_assessed` compatibility state. The live
drift endpoint can still flag changes to catalog bundle identities and marker
availability recorded by scans.

## Publish increments or propose the next major

For a patch/minor increment, change the declaration version and supply the
entry's observed `current_published_version`:

```json
{
  "declaration": "<ID-free declaration for 1.0.1>",
  "expected_current_version": "1.0.0",
  "confirmed": true
}
```

Send it to `PUT /application/data-products/123`. A successful increment returns
200, outcome `published`, its release ID/version and Product details.
Patch/minor releases do not need another ownership acknowledgement while the
owner remains unchanged. Owner transfers keep the existing administrator
nomination, human acceptance and minor-release requirements.

To propose 2.0.0, use the same path with `version: 2.0.0` and the predecessor's
current version. The API stages a separate entry, returns 202 and its **new**
numeric ID with `created_new_major: true`. The new major needs its own UI
acceptance; only then does it become Published and acquire its release/YAML.
Use that new entry ID for 2.x increments. Identical retries reuse the pending
entry or immutable published release, not another task.

A declaration awaiting acceptance cannot be replaced silently. Changed content
returns 409; a steward must review the pending proposal through the existing
management workflow. Optimistic validation is advisory and does not reserve
catalog identities, Assets or publication authority.

## Declaration and validation rules

- Structured programmatic outputs support **tables**. A declaration with
  `data_format: unstructured` in the root Marketplace custom properties
  supports Unity Catalog OKF bundle roots of kind `volume` or `directory`.
  Omit `data_format` for the historical structured behavior.
- Each OKF output mapping uses the exact scanned `qualified_name` and declares
  `format: okf`, `entry_point: index.md` and
  `validation_evidence: okf-validation.json`. Both files must be present
  directly under the selected root. The declaration references the bundle as
  a single asset, and Marketplace records evidence and content compatibility
  as unassessed.
- Product families retain their data format. Overlapping OKF paths cannot be
  assigned to different families.
- `domain_id` may be omitted; the token is authoritative. The standard `domain`
  name must still match its exact assigned domain.
- Every `qualified_name` must match one existing, authorized, eligible Asset
  exactly, including case and punctuation. Its effective Data Domain must
  match the token's domain.
- Choose exactly one existing enabled owner by direct
  `owner_reference_kind: john.doe` or
  `owner_email_reference_kind: john.doe@example.test`.
- `logical_name` is optional internal documentation; it does not establish
  identity or need to match the Asset's name.
- Every new release must exceed the family's highest published semantic
  version and satisfy existing compatibility rules. Authorized exact retries
  reuse immutable evidence.
- Assets cannot be reused across Product families. A new major may reuse its
  own family's Assets. Table schema evidence does not implicitly include
  discovered columns as Product memberships.
- These adapters normalize ID-free YAML/JSON into a complete, validated ODPS
  declaration with server UUID before staging. Stored YAML is this complete
  declaration, **not the original ID-free YAML bytes**. Existing generic
  publication endpoints preserve their original raw-YAML contract.

FastAPI OpenAPI is the authoritative request/response contract. See also the
[Product code of conduct](../server/app/data_products/README.md).
