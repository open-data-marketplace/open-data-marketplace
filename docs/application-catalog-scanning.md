# External application catalog scanning

After a scan completes, use [application Asset discovery](application-asset-discovery.md)
to browse retained Assets by Source System and discovered catalog ID, look up
exact Qualified Names and check existing direct Product usage. Scan counts are
not an Asset list and do not establish which Assets are available for a new family.

Applications can opt into scanning one authorized Unity Catalog before using the
existing [Data Product API](application-data-product-api.md). In Settings → External
apps, administrators select these independent registration-level grants:

| Grant | Operation |
| --- | --- |
| `catalog_scan_scope_read` | Read authorized persisted catalog scope |
| `catalog_scan_submit` | Submit one catalog metadata scan |
| `catalog_scan_job_read` | Read this application's own jobs |

Existing applications gain no scanning rights automatically. Grants span the
registration's tokens; there are no per-token permission ceilings. Older admin
clients omitting `scan_permissions` preserve existing grants on update. An explicit
empty list revokes them. Publication capability remains independent and unchanged.

## Databricks Unity Catalog source permissions

The recommended least-privilege setup is a source connection bearer token for a
user or service principal with `BROWSE` on each target catalog:

```sql
GRANT BROWSE ON CATALOG `target_catalog` TO `scanner_principal`;
```

For catalog, schema, table/view and available column metadata discovery, no
`SELECT`, `USE CATALOG`, `USE SCHEMA`, ownership or metastore-admin grant is
required. The principal must also be able to authenticate to the configured
workspace and access the target catalog through its workspace bindings.
These Databricks grants are separate from the Marketplace application grants above
and do not bypass Marketplace's published scan scope or Data Domain authorization.

Connection tests, immediate catalog discovery, scope previews, legacy scans,
durable staged scans and optional table-detail reads send `include_browse=true`.
Registered volume metadata requests also send this flag. The scanner uses REST
metadata APIs, not SQL queries against table rows, and does not retry denied reads
with broader privileges.

`include_browse=true` expands the ordinary permission-filtered results; it does
not require `BROWSE` when the principal already has sufficient ordinary access.
Existing `USE CATALOG` + `USE SCHEMA` + `SELECT` access (or appropriate ownership/
administration) remains supported automatically by the same metadata request.
No separate SQL `SELECT`, privilege change, or second request with a different
token is needed. Lack of `SELECT` must never block a BROWSE-authorized setup.

Catalogs invisible through both permission paths are not returned by Databricks
and are not added to the current discovery result. Within a visible catalog,
accessible metadata remains discoverable even if a sibling catalog or schema
is denied. Denied populations receive explicit `forbidden` /
`permission_denied` evidence; other populations continue, and the scan reports
partial success rather than claiming the denied population was empty.
Previously scanned Assets are preserved, not deleted or marked missing because
access was denied. Authentication failures, network failures and malformed
responses remain errors, not permission-based exclusions.

Databricks can return only selective metadata for a browse-only principal.
Missing comments, types, view definitions or declared dependencies are not
fabricated. If requested column metadata is unavailable, the affected population
is incomplete with `column_metadata_unavailable`; observed Assets are retained,
but that population cannot certify missing Assets. Optional lineage still reports
unavailable or forbidden evidence rather than treating it as an empty dependency
list. `BROWSE` does not guarantee identical metadata to a data-reading principal.

**Keep `include_volumes=false` (the default) for a BROWSE-only scan.** The optional
volume scan also traverses file/directory metadata through the Files API, which
requires `USE CATALOG`, `USE SCHEMA` and `READ VOLUME` for the relevant volumes.
`BROWSE` alone does not authorize that traversal; denied directories remain
explicitly incomplete. No file contents are downloaded by the metadata scanner.

See the Databricks [privileges reference][uc-privileges] and
[table-list API][uc-tables] for the browse-only metadata contract.

[uc-privileges]: https://docs.databricks.com/aws/en/data-governance/unity-catalog/access-control/privileges-reference#browse
[uc-tables]: https://docs.databricks.com/api/uc-tables/v1/list-tables.md

## Authorization boundary

The registration supplies the exact Data Domain. Requests cannot select another
domain, change configuration, edit mappings, or access generic REST/MCP routes.
Only an explicit valid application bearer is accepted; browser cookies and agent
credentials cannot substitute or provide fallback.

A catalog must have a positive persisted observation and a replacement-safe native
identity, an active supported Unity Catalog connection, and an existing published
source policy. Uniform exact-domain source inheritance and active mapping-group
authority are supported. Exclusions remain mandatory. Foreign, Enterprise shared,
Unassigned, conflicting, unresolved and held catalogs are hidden. Nested
reservations, potentially foreign future-schema rules and retained explicit
foreign/shared/unassigned Asset overrides prevent whole-catalog authority. Unknown
ownership is rejected rather than inferred from currently visible children.

## Endpoints

### Read persisted scope

`GET /application/scan-scope?offset=0&limit=50`

Offset is nonnegative; limit is 1–100. Authorization precedes totals/pagination;
ordering is Source System ID then inventory ID. Responses contain `domain_id`,
`items`, `total`, `offset`, `limit`. Each item contains source ID/display name,
catalog ID/name/qualified name, effective domain ID, `scan_eligible: true`, source
policy ID/version, optional group-policy ID/version, opaque `scope_revision`,
`last_observed_at`, and `live_existence_verified: false`.

Listing does not discover names, test connections or start work. Inventory IDs
identify observations rather than rename-proof physical objects. Revisions bind
provider identity, locator, published policies/grants, source configuration and
explicit ownership inputs without exposing their contents. Stale inventory is not
proof that the remote object still exists; execution verifies the target again.

### Scope-list execution and deployment

Scope discovery is persisted-only. Exact totals still evaluate all candidate
catalogs with the canonical evaluator, including regex/glob rules, delegated
reservations and conservative future-schema checks. Sources are prepared once
per request; inventory is read in source/ID keyset windows of 200 catalogs.
Authorization and batched override vetoes precede offsets. Only returned catalogs
need their exact revision inputs and group-policy versions. No visibility or
revision cache spans requests. Submission, polling and execution still perform
fresh authorization; live writes retain Source → catalog → connection/policy
locking order.

Overrides include retained missing, excluded and manual Assets. Scalar reads
replace descendant Asset ORM hydration for listing. The revision format and its
sorted explicit-assignment tuples are unchanged; a selected catalog with many
explicit assignments still has proportional revision work. A concurrent veto
during page hydration fails explicitly with `SCAN_SCOPE_UNAVAILABLE`; it never
returns a silently shortened page. Refresh the advisory scope before submitting.

The PostgreSQL baseline includes two nonunique partial Asset indexes for the
optimized reader. These indexes contain
rows where `data_domain_id IS NOT NULL` or the exact-case assignment mode differs
from `inherited`. Ordinary inherited rows do not enter these indexes. The root
lookup preserves the existing column's case-insensitive comparison; descendant
bounds use C collation and a slash-delimited prefix. Exact provider identity
matching elsewhere is unchanged.

The matching `source_system_id + 0` and `source_system_id - 0` expressions are
intentional: they preserve the source value while preventing a stale source-only
estimate from choosing the other collation's index as a growing-prefix scan.
Their zero and inherited-mode constants remain SQL literals so generic prepared
plans can prove expression/predicate compatibility. Isolated tests cover both
normal and generic plans without refreshing statistics. Alembic's existing
index-collation reflection adapter also covers the new exact-case index.

Explicit assignment, locator, and source changes maintain the indexes.
Observations of ordinary inherited Assets add no entries.

The opt-in PostgreSQL API benchmark is
`tests/external_applications/test_scan_scope_performance.py::test_retained_rehearsal_scope_benchmark`.
It needs `UNITY_SCOPE_REFERENCE` pointing to a retained rehearsal's sanitized
`private.json`, and `UNITY_SCOPE_BENCHMARK_OUTPUT` under project `test-results/`.
It copies catalog/policy projections through an explicitly read-only connection
into a disposable test schema; it never reuses that rehearsal's revoked token or
changes its records. The output directory must also contain the frozen pre-change
`before-scan-authorization.py` and `before-scan-service.py` module copies (for this
change the pre-change revision is `ba6a8ad7a3ed717bc8e516a827e079068db917e1`).
The comparison uses real bearer authentication and FastAPI requests, three rotated
repetitions per implementation, exact full-response equality and SQL counters.
Do not interpret this catalog-only workload as a new ingestion/stress acceptance.

### Submit one catalog

`POST /application/catalog-scan-jobs`, with `Idempotency-Key`:

```json
{
  "source_system_id": 7,
  "catalog_id": 318,
  "expected_scope_revision": "<revision returned by scope listing>"
}
```

Extra fields are forbidden. The server enables tables, views, columns and
containment for exactly this catalog, honoring published exclusions and the
source's pinned lineage setting. It never creates an implicit baseline policy.
The request receipt and existing queued sync run commit atomically.

New work returns 202, a public job UUID (`id`), `status_url`, and restricted job
details. `Location` supplies the polling URL; `Retry-After: 5` recommends five
seconds between polls. A nonblank key of at most 128 characters belongs to the
registration, not a token. Retry the identical original body/key after transport
failure: the original job is returned, 202 while active and 200 when terminal.
Another body returns 409 `IDEMPOTENCY_CONFLICT`.

An authorized stale selection returns 409 `SCAN_SCOPE_CHANGED`. Another active
manual/scheduled/application run returns 409 `SOURCE_BUSY`, without identifying
that job or consuming the key. Missing/foreign/hidden scope returns uniform 404;
invalid credentials 401, missing grants 403, malformed input 422, rate exhaustion
429 with `Retry-After`. Every replay repeats authorization. Source deletion retains
consumed keys but makes jobs/retries unavailable (404); retry cannot resurrect work.

### Poll owned work

`GET /application/catalog-scan-jobs/{job_uuid}`

Only the submitting registration can poll, including through its valid rotated
tokens. Same-domain applications cannot share job access. Every poll rechecks the
current credential/grant, original domain and current catalog visibility. Responses
contain authorized identifiers, queued/started/completed timestamps, lifecycle
status, metadata outcome/completeness and committed counters, separate lineage
status/completeness, sanitized error codes, and readiness. They never return raw
run models, provider payloads, configuration, policy snapshots or lease material.

## Execution and readiness

The existing queue, worker, one-active-run-per-source rule, leases and commit
fencing are reused. Application authority is an additional live veto during worker
preparation, safe boundaries and commit. Expiry/revocation of the submitting
credential (including rotation), lost grants or changed application authority
prevent later commits. Already committed valid batches remain. Pinned policy inputs
are not rewritten or broadened. Existing policy/grant mutation guards and atomic
setup cancellation continue to apply.

The exact requested catalog must be positively observed with its pinned provider
identity. Absence, rename and same-name replacement never establish readiness.
An application scan refuses provider-ID matches retained in another catalog,
including type evolution or previous containment replacement. A source-managed
scan must resolve those moves; ordinary source-managed identity rules are preserved.
Lineage candidate SQL narrows to requested catalogs before applying its limit.

Lifecycle status is `queued`, `running`, `succeeded`, `partially_succeeded`,
`failed` or `cancelled`. Metadata separately exposes `outcome`, `target_observed`,
`complete`, and committed `counts`; lineage exposes `status` and `complete`.

`readiness.ready_for_publication_validation` becomes true only after positive
target observation, complete required eligible metadata/authoritative column
enumeration, finalized scanner receipts, and the durable terminal commit.
`basis` is `completed_job_catalog_scope`, with `assessed_at` and
`publication_validation_required: true`. Lineage-only failure may leave metadata
ready; partial metadata, failure and cancellation cannot. A completely scanned
empty catalog may contain no publishable tables.

Readiness is historical evidence, not a reservation or a guarantee that every
Product reference exists or remains valid. Publication checks current catalog identity, eligibility, domain, lifecycle,
ownership, family and version rules. Structured outputs use column evidence
where applicable. Unstructured outputs reference active Unity Catalog OKF bundle
roots with both marker files present in scanned metadata. Marker presence does
not assess the producer validation evidence. OKF selection also requires fresh
root and marker observations when a containing volume or schema is reobserved.
Permission-filtered omissions can therefore remove publication eligibility while
retaining historical Asset identities.

Submission and polling have process-local IP/global protections and authenticated
per-application budgets spanning credentials. These are not cluster-wide quotas.

## Pipeline example

Supply the secret through the environment without printing it or retaining it in
logs. Keep the original selected body/key for uncertain retries. Page through scope
results if more than 100 catalogs are authorized.

```python
import os
import time
from pathlib import Path
import httpx

with httpx.Client(
    base_url=os.environ["MARKETPLACE_URL"],
    headers={"Authorization": "Bearer " + os.environ["MARKETPLACE_APPLICATION_TOKEN"]},
    timeout=30,
) as client:
    scope = client.get("/application/scan-scope", params={"offset": 0, "limit": 100})
    scope.raise_for_status()
    catalog = next(item for item in scope.json()["items"] if item["catalog_id"] == 318)
    response = client.post(
        "/application/catalog-scan-jobs",
        headers={"Idempotency-Key": os.environ["PIPELINE_SCAN_KEY"]},
        json={
            "source_system_id": catalog["source_system_id"],
            "catalog_id": catalog["catalog_id"],
            "expected_scope_revision": catalog["scope_revision"],
        },
    )
    response.raise_for_status()
    job = response.json()
    while job["status"] in {"queued", "running"}:
        time.sleep(5)
        response = client.get(job["status_url"])
        response.raise_for_status()
        job = response.json()
    if not job["readiness"]["ready_for_publication_validation"]:
        raise RuntimeError("Catalog metadata is incomplete; inspect its sanitized outcome")
    # The reviewed declaration contains the actual imported table's exact Qualified Name.
    declaration = Path(os.environ["PRODUCT_DECLARATION_FILE"]).read_text()
    staged = client.post(
        "/application/data-products",
        headers={"Idempotency-Key": os.environ["PIPELINE_PRODUCT_KEY"]},
        json={"declaration": declaration, "confirmed": True},
    )
    staged.raise_for_status()
    product_id = staged.json()["data_product"]["id"]
    validation = client.post(
        f"/application/data-products/{product_id}/validate",
        json={"declaration": declaration},
    )
    validation.raise_for_status()
    if not validation.json()["valid"]:
        raise RuntimeError("Resolve the Product validation issues before publication")
    # The major stays pending until its assigned human acknowledges ownership in My tasks.
    # Poll GET /application/data-products/{product_id} to observe the resulting immutable release.
```

For an existing acknowledged major, validate with its observed
`expected_current_version`, then `PUT /application/data-products/{product_id}`
with the same declaration/version precondition and `confirmed: true`. Patch/minor
publication returns 200; a next major returns 202 and requires its own human
acknowledgement. See the existing Product API for the complete release workflow.

## Retry-key locking across Sources

A consumed engineering idempotency key stays bound to its original Source and
canonical request, including coalesced aliases and deletion tombstones. A changed
payload cannot choose which Source is locked for that existing key.

Submission first reads the exact key/alias binding without row locks, locks that
Source (or the requested Source for an unbound key), and revalidates the live
application and credential under locks. It rereads the binding before locking the
canonical receipt. If a concurrent first submission has just bound the key to a
different Source, submission rolls back the still-read-only transaction, releasing
**all** Source/application/credential locks, and retargets once. The fresh attempt
rechecks authority; the early read is never authorization to enqueue or replay.
Normal service writers never change a consumed key's Source. A repeated binding
change fails explicitly rather than looping or accepting contradictory evidence.

This preserves the Source-wide mutex shared with worker commit fences. A worker
may hold `Source A → run A → receipt A` while checking application authority.
The old conflicting retry could hold `Source B → application` while waiting for
`receipt A`, forming a deadlock. The corrected retry takes `Source A` before
application/receipt locks and therefore serializes with that worker. Generic
retries of database errors and longer SQL timeouts are unnecessary for this cycle.

No API shape, matching rule, authorization boundary, receipt identity, admission
allowance or database schema changes. Exact indexed binding lookups project only
small identity fields. Normal response construction and atomic enqueue/receipt
commit remain unchanged. Replay still checks current visibility and permissions;
revocation while waiting or retargeting can veto the request.

### Databricks direct tags

A Databricks Unity Catalog metadata scan refreshes direct tags on the eligible
catalogs, schemas, tables, views, columns and volumes it observed. Tag
refresh runs independently of structural fingerprints, including on scoped and
unchanged rescans. Canonical source-local asset identities determine which
Marketplace assets receive the assignments. OSS Unity Catalog and individual
volume directories and files are outside native tag coverage.

The REST adapter uses the paginated Databricks entity tag assignment API and
requires no SQL warehouse. The Databricks-native adapter also uses its configured
warehouse to read authorized direct tags from information schema in bounded
batches. It confirms apparent removals and ambiguous empty values using REST.
Missing SQL relations, incomplete results, or permission failures fall back
to the REST tag API. Successful REST enumeration can establish an empty
assignment set. Denied, malformed or incomplete REST results retain existing
links on the affected assets and prevent the scan from reporting tag completion.

Both readers reuse the shared Marketplace tag registry. Ordinary and governed
assignments are metadata labels and do not change source policies, Marketplace
classifications or access. Parent tags stay on the asset where they were
directly assigned. See [Databricks tag semantics](https://docs.databricks.com/aws/en/database-objects/tags)
and the [tag assignment API](https://docs.databricks.com/api/uc-entity-tag-assignments/v1/entity-tag-assignment).
