# External Applications

Applications with the **Read Assets** permission can use [read-only Asset discovery](application-asset-discovery.md)
to find retained catalog Assets in their token's Data Domain and inspect compact
direct Data Product usage, including draft reservations. These reads use the
independent `asset_read` capability and do not enable scanning or source management.

Separate `asset_metadata_write` and `asset_ownership_write` grants enable
[Asset description and explicit Data Owner updates](application-asset-discovery.md#update-descriptions-and-data-ownership).
They start disabled and require `asset_read`. They grant no technical metadata,
publication, domain reassignment or User-management authority.

Applications may also receive explicit [catalog scanning permissions](application-catalog-scanning.md).
These start disabled and are managed independently of publication; they grant no
source configuration or MCP access.

Independent [relationship and persisted lineage read permissions](application-relationship-lineage-api.md)
expose direct Asset relationships, published Business Term assertions, Glossary
relationship vocabulary and bounded technical data flow. Both endpoints of an
edge must be readable in the application's exact domain. These grants start
disabled and do not enable graph writes, live provider requests or scans.

The separate `lineage_write` grant enables [application-owned lineage maintenance](application-relationship-lineage-api.md#connect-and-maintain-application-lineage).
Source and target independently accept Asset IDs or exact Qualified Names. Both
endpoints must have the application's exact effective Data Domain; only unassigned
Assets may use an unambiguous effective Data Owner on its domain roster as a
fallback. Explicit foreign assignments remain forbidden. Existing human/provider
edges and retained provider observations are protected. The grant starts disabled
and requires `lineage_read` and `asset_read`; existing presets are unchanged.

The separately granted [Data Quality API](application-data-quality-api.md) reads
domain-owned Checks, Results and catalog mappings, creates application-owned Checks,
publishes their Results, and collects Soda evidence for one exact Unity Catalog
name. Its quality permissions do not enable physical metadata scanning or writes
to another provider's Checks.

Applications with `glossary_read` can [search public Glossaries and read published
Business Terms](application-catalogue-read-api.md). The independently selected
`domain_responsibility_read` grant lists domain owners and stewards by User ID
and display name. Both grants start disabled, including for existing applications;
administrators must explicitly select them. Neither grants write or publication
rights.

Separately selected `glossary_write` and `business_term_create_draft` grants enable
[public Glossary authoring and first-draft Business Term creation](application-catalogue-read-api.md#glossary-authoring-and-draft-term-creation).
They require `glossary_read` and start disabled. Writes preserve contribution
pauses, exact-domain scope, human ownership and application audit attribution;
they do not authorize Term publication or ownership transfers.

Separate `business_term_read_draft` and `business_term_write` grants enable
[editing existing Term content](application-catalogue-read-api.md#term-editing-and-publication).
The independent `glossary_publish` grant authorizes publication of an exact
current Term content draft without a separate human approval. These grants start
disabled. Glossaries themselves retain their public/private visibility model;
they do not have a draft/publication lifecycle. Ownership, hierarchy and pending
relationship or Product-link proposals remain outside these content APIs.

## Practical developer guides

Open **Developer portal → Guides** for walkthroughs with selectable, copyable
requests generated from the deployed backend OpenAPI. The page never executes
an example. Existing Quickstart, Product publication and Quality Result guides
remain available.

| Guide | Walkthrough |
| --- | --- |
| Update Asset descriptions | Select `asset_read` and `asset_metadata_write`, discover the Asset, review its current description, set or clear it, and verify/reconcile uncertain responses. See the [description contract](application-asset-discovery.md#update-descriptions-and-data-ownership). |
| Scan an authorized catalog | Select current persisted scope and revision, queue one catalog with a retained retry key, poll the owned job and assess metadata readiness separately from publication. See the [scan contract](application-catalog-scanning.md). |
| Maintain Manual Assets | Obtain an explicit per-source grant, list or look up canonical global names, create a Table/View, apply version-guarded edits and rename while preserving IDs. See [Manual Asset maintenance](#maintain-assets-in-a-manual-source-system). |
| Update Asset ownership | Enable `asset_read`, `asset_ownership_write` and `domain_responsibility_read`; find an Asset ID, look up a human `user_id`, assign the explicit owner and read back the saved assignment. Clearing ownership restores inheritance. See the [Asset contract](application-asset-discovery.md#update-descriptions-and-data-ownership). |
| Create a Glossary and Term | Enable `glossary_read`, `glossary_write`, `business_term_create_draft` and the responsibility lookup; choose human owners, check for an existing public Glossary, create the container and retain the draft Term receipt. Optional draft reading and publication have separate grants. See the [authoring contract](application-catalogue-read-api.md#glossary-authoring-and-draft-term-creation). |
| Edit and publish a Term | Read the workspace and ETag, replace the content, then publish its exact current revision with the separately granted `glossary_publish` permission. Refresh after conflicts and use the human workflow for pending relationship/Product-link proposals. See the [Term contract](application-catalogue-read-api.md#term-editing-and-publication). |
| Report Issues and progress | Create with a durable UUID request key, append evidence, start human-planned work and submit for verification. Refresh the Issue version after every write; assignment and approval decisions remain human-only. See the [Issue contract](application-issue-api.md). |
| Read relationships and lineage | Find retained Asset and published Term IDs, read direct relationships and Glossary type vocabulary, then inspect bounded persisted technical lineage. Required graph grants are independent; containment is structural context and an untruncated graph is still only the readable domain subset. See the [graph contract](application-relationship-lineage-api.md). |

Stable guide destinations use `#developer-portal?section=guides&guide=` with
`asset-description`, `catalog-scanning`, `manual-assets`, `asset-ownership`, `create-glossary-term`, `edit-publish-term`, `issue-progress`
or `relationships-lineage`. Set
`BASE_URL` and `APPLICATION_TOKEN`; save selected IDs in the named shell
variables. Replace numeric IDs and locator/version placeholders inside JSON before
running: quoted heredocs do not expand shell variables. Each request step explains
expected results, pagination, error responses and scope restrictions. Asset
description/ownership and Glossary/Term creation have no ETag or idempotency-key
contract; reconcile uncertain writes before retrying. Term workspace edits/publication retain their separate ETag
and exact-revision guards. Issue creation requires a UUID `Idempotency-Key`;
evidence/progress updates use the current `expected_version`, not that request key.
Catalog scans use the selected scope revision and a retained submission retry key;
Manual Asset edits use the opaque `version` from the last read.

Human and shared operations in full Swagger describe their separate role,
record-ownership and workflow boundaries. See [human API authorization](human-api-authorization.md)
for interpreting role-grant and conditional alternatives; an administrator is
not automatically the assigned Product Owner or copied Contract approver.

## API permissions

Separately granted [Issue APIs](application-issue-api.md) support scoped discovery,
intake, evidence and progress updates. `issue_read`, `issue_create`,
`issue_evidence_write` and `issue_workflow_write` start disabled. Writes require
Issue contribution availability and current versions; creation uses a UUID retry
key. Ownership, plan approval, verification approval, closure and risk acceptance
remain human decisions. Applications retain their own timeline and audit identity.

Settings → External apps uses the server-owned application API permission catalogue.
Administrators choose explicit read, write and publication operations within one
accountable Data Domain. New registrations start with **no API permissions**;
creating a credential grants no additional authority. Product discovery, Asset
reads, draft creation, declaration validation and publication are separately
selectable. Required supporting grants are selected together in Settings.

The catalogue groups Assets, Data Products, Glossaries and Terms, Lineage,
Data Quality, Issues, Domain responsibilities and Catalog scanning. Unsupported application APIs appear
as **Not available yet** and cannot be granted. Manual Source grants remain
separate per-source authorizations and are not replaced by a global permission.

The compact registration form presents each capability independently in a business-area
matrix. Search and **Selected only** filter the display without changing grants.
**View affected APIs** opens the complete area's current descriptions, prerequisites
and HTTP operations without leaving the form. The Developer portal link opens in a
separate tab so unsaved edits remain available.

**Custom** keeps the current selection. **Catalogue reader**, **Product publisher**
and **Quality provider** replace it with explicit, reviewed capability lists in
`client/src/services/applicationPermissionSelection.ts`. Presets are conveniences,
not stored roles or authorization policies. They include only available capabilities
and their explicitly listed prerequisites; new capabilities never enter them
automatically. Manual checkbox changes return the form to Custom. Opening an existing
application never reapplies a preset or changes its saved grants.

`GET /admin/external-applications/permissions` returns the reviewed catalogue to
human administrators. Registration inputs accept `api_permissions` as the complete
selection; `[]` revokes the API catalogue permissions. Omitting it on update preserves the
saved selection. Separately managed per-source Manual Asset grants are preserved
when this selection is saved or cleared. Disable the application or revoke its
credentials to stop all of its access. The legacy `scan_permissions` input still updates only scanning
and quality grants; do not combine it with `api_permissions` in one request.
All credentials for a registration share its current grants. Revocation applies
to the next request without rotating credentials. Existing ownership, workflow,
provider ownership and exact-domain restrictions continue to apply.

OpenAPI operations carry `x-application-permissions` and `x-application-scope`;
the root `x-application-permission-groups` contains the same catalogue used by
Settings. Every documented HTTP operation also carries `x-access`, with separate
alternatives for Human browser sessions, External agents, External applications
and anonymous access where supported. Each alternative describes permissions,
Data Domain scope, conditions and human approval steps. Contextual human rights
depend on platform roles, domain responsibilities and resource ownership; they
are evaluated through `/authorization/capabilities`, rather than represented as
application grants. Anonymous catalogue reads still require sign-in in private
access mode.

Swagger uses operation-specific `browserSession`, `agentBearer` and
`applicationBearer` security alternatives. Its operation descriptions render the
same access metadata, including the human ownership acknowledgement required for
publication. Bearer permission codes are extension metadata, not OAuth scopes.
Documentation never bypasses the authentication dependencies or business services.

The Developer portal discovers application-supported operations from `x-access`
in the deployed OpenAPI document. `x-application-reference` provides grouping,
stable guide identifiers and optional illustrative examples. Backend presentation
examples never admit an operation: a new operation must have its reviewed
permission mapping or the explicit per-source Manual Asset maintenance boundary.
There is no frontend reference-operation allowlist. Publishing guides also load
their request examples from the deployed contract; unsupported operations offer no
stale copyable request. Operations without curated examples derive required write
fields from their request models. Sample IDs, source codes and body values must be
replaced before use. Shared publication APIs and
Manual Source APIs appear alongside `/application` routes.

The application OpenAPI download selects the same operations, keeps their reachable
request/response schemas, removes browser credential parameters and restricts
authentication/access alternatives to the application caller. It preserves the
full contract in memory. Existing guide URLs remain supported; Settings API-details
links resolve a method/path directly against the deployed contract.

Migration `pg_0006_application_permissions` preserves every stored grant and adds
`asset_read` only to existing application identities carrying `data_product_get`,
which previously authorized those Asset reads. Agents are untouched. No new
Glossary, Lineage or Issue access is enabled. Downgrade refuses existing
application identities because older code cannot represent selective authority.

## Registration and credential flow

Open Settings → External apps as a human administrator. Register a name,
description and accountable Data Domain. Registration generates no credential.
Select Generate token on the saved application, choose a Temporary lifetime and a
future local expiry time, then generate and copy the secret from the one-time panel.
The existing explicit Permanent option is also supported, matching agent lifetime
policy; it is not the default. Only SHA-256 digests and prefixes are persisted.
Ordinary responses contain no plaintext token or digest and administration responses
use `Cache-Control: no-store`. Secrets remain in component memory, never local or
session storage; leaving the application panel discards them.

Administrators can edit/disable the registration, change an active token's expiry,
rotate, revoke, immediately expire or remove a credential entry. Rotation preserves
the stable application and expiry and revokes the old secret atomically. Inactive
tokens cannot be reactivated by changing their expiry. Deleting a registration
soft-deletes/disables it and revokes all credentials; immutable publication foreign
keys and audit attribution remain intact. Missing/deleted domains disable
authentication. Changing an issuer's user role does not impersonate that user or
change the application's own capability; deleting that user retains the existing
credential-cascade behavior. Existing agent API paths and tokens remain valid.

The administrator API is:

| Method             | Path                                                         | Operation                              |
| ------------------ | ------------------------------------------------------------ | -------------------------------------- |
| GET / POST         | `/admin/external-applications`                               | List / register applications           |
| GET / PUT / DELETE | `/admin/external-applications/{id}`                          | Read / configure / delete registration |
| POST               | `/admin/external-applications/{id}/tokens`                   | Generate a token                       |
| PATCH              | `/admin/external-applications/{id}/tokens/{token_id}`        | Change active expiry                   |
| POST               | `/admin/external-applications/{id}/tokens/{token_id}/rotate` | Rotate and reveal replacement once     |
| POST               | `/admin/external-applications/{id}/tokens/{token_id}/expire` | Expire immediately                     |
| DELETE             | `/admin/external-applications/{id}/tokens/{token_id}`        | Revoke                                 |
| DELETE             | `/admin/external-applications/{id}/tokens/{token_id}/entry`  | Remove credential entry                |

Configuration inputs forbid client type, role and arbitrary internal grants.
Only available, reviewed API permissions can be selected. The optional
`scan_permissions` field accepts the three metadata scanning grants and seven
independent Data Quality grants; older
clients omitting it preserve existing optional API permissions on update. An immutable
single-table discriminator and typed ORM subclasses isolate agent-specific comments,
contracts and other relationships. Application IDs cannot be used in agent CRUD or
token routes, and agent IDs cannot be used in application routes.

## Publication API boundary

The legacy publication operations below also admit ApplicationPrincipal under their
individual grants. The path-based Data Product, Asset, scanning and quality APIs
are documented in their linked guides; general catalogue and administrator
endpoints remain outside this application boundary:

| Method | Path                                             | Purpose                                       |
| ------ | ------------------------------------------------ | --------------------------------------------- |
| POST   | `/data-product-publication-drafts`               | New independent unpublished owner proposal    |
| POST   | `/data-product-publications/validate`            | Advisory declaration validation               |
| POST   | `/data-product-publications`                     | Confirmed validated publication / exact retry |
| GET    | `/data-products/{id}/releases?offset=0&limit=20` | Stored release history                        |
| GET    | `/data-products/{id}/releases/{version}`         | One immutable release and result              |
| GET    | `/data-products/{id}/releases/{version}/yaml`    | Stored original or serialized immutable YAML  |

Publication-detail, asset-membership and live drift endpoints, general catalogue
APIs, Settings administration, browser sessions and MCP tools/discovery do not
admit applications. Explicit bearer credentials never fall back to a human cookie,
even when both are supplied. Existing explicitly granted agent publication access
remains unchanged; sharing storage grants no publication permission to other agents.

The exact assigned domain is checked against the resolved target, predecessor and
publication root. Machine publishers' referenced Assets must resolve from active
Source Systems in that same Data Domain. Owner references must resolve to an enabled
human using the existing exact username/email policy; applications cannot sign in
as or acknowledge ownership for that person. Initial independent publication needs
an unpublished ownership draft and human acknowledgement. Existing version,
predecessor/successor, retry, compatibility and membership-retention rules are reused.
A failed declaration or cross-domain request rolls back without partial release or
membership changes. Accountable application domain, Asset Data Owner and Data
Product Owner remain separate concepts.

Release responses include `actor_application_id`; `actor_user_id` and
`actor_agent_id` are null for application publications. Immutable actor snapshots
use `kind: external_application`. Audit receipts use `actor_kind: application` and
`application_id`, with no User or Agent attribution. Human administrators can filter
that actor kind in Settings → Audit log. Publication channel remains the trusted
`api` channel and Product creation provenance remains immutable.

## Publication request example

Use a valid ODPS declaration from the [existing programmatic publication guide](try-programmatic-publication.md).
Its family, Product, owner, Data Domain and Qualified Names must identify actual
records authorized for this application's assigned domain. Use separately granted application Asset and Product discovery to find these
values, or supply them from an already authorized publishing configuration. For an existing acknowledged Product,
create a validation envelope and submit it to the actual backend endpoint:

```bash
# Run from server/; declaration YAML stays exact inside the JSON request envelope.
uv run python - <<'PY'
import json
from pathlib import Path
request = {
    "declaration": Path("data-product.odps.yaml").read_bytes().decode("utf-8"),
    "data_product_id": 123,
    "expected_current_version": "1.0.0",
}
Path("publication-validation.json").write_text(json.dumps(request))
PY

curl --fail-with-body "$BASE_URL/data-product-publications/validate" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @publication-validation.json > publication-preview.json
```

Replace `123` and `1.0.0` with the actual major-entry ID and current version. The
YAML must declare the supported next version, such as `1.0.1`. Validation inputs
forbid `confirmed`; confirmation belongs only to the publication request. Check
`ready_to_publish` and all advisory requirements before publishing. For a new
independent family, use `/data-product-publication-drafts`, complete the normal
human owner task, and then validate against its returned Product ID.

```bash
uv run python - <<'PY'
import json
from pathlib import Path
request = json.loads(Path("publication-validation.json").read_text())
preview = json.loads(Path("publication-preview.json").read_text())
if not preview["ready_to_publish"]:
    raise SystemExit("Complete the publication requirements before retrying")
request.update(confirmed=True, expected_revision=preview["expected_revision"])
Path("publication-request.json").write_text(json.dumps(request))
PY

curl --fail-with-body "$BASE_URL/data-product-publications" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @publication-request.json

curl --fail-with-body "$BASE_URL/data-products/123/releases/1.0.1/yaml" \
  -H "Authorization: Bearer $APPLICATION_TOKEN"
```

`BASE_URL` is the configured API base URL (the local backend uses
`http://127.0.0.1:8000`; the Vite `/api` prefix is a development proxy). Obtain
`APPLICATION_TOKEN` from the one-time panel or the application's secret management;
never log it or use verbose credential-bearing HTTP diagnostics. The existing
publication operation returns an identical immutable receipt for an exact retry;
changed content/version/concurrency is revalidated rather than silently overwritten.

## Migration and downgrade

The frozen PostgreSQL baseline retains shared `external_agent` and
`external_agent_token` storage, immutable client discriminators and typed
application attribution. Migration `pg_0006_application_permissions` preserves
existing selected grants and the previously implicit Asset-read access without
changing credentials, identity IDs or publication history. New registrations
receive no implicit publication rights. Downgrade refuses existing application
identities because older code cannot represent their selective API authority.

## Optional Asset description intents

Application publication remains restricted to its selected capabilities. An omitted
mapped description preserves the catalog value and requires no extra grant.
Explicit publication set/clear intents still receive structured HTTP 403 rather
than silently ignored changes. The new description grant authorizes only the
dedicated Asset PATCH endpoint; it does not expand publication APIs. See
[the shared publication description contract](data-product-asset-descriptions.md).

## Maintain Assets in a Manual Source system

One Manual Source system represents one database. Tables and Views belong
directly to that source, and a Column belongs to one Table or View. Signed-in
Marketplace users use their existing Asset permissions. External Applications
send their bearer token and need an explicit grant for each source. The
Application, Source system, and any Asset it reads or writes must share a Data
Domain.

An administrator grants or revokes access with
`PUT /admin/external-applications/{application_id}/manual-source-grants/{source_code}`
and a body of `{"enabled": true}` or `{"enabled": false}`. A GET on the same
path returns the configured grant.

| Method | Path relative to `/manual-sources/{source_code}/assets` | Purpose |
| --- | --- | --- |
| GET | Base path | List Assets using `after_id` and `limit`, or look up one by `global_asset_name`. |
| POST | Base path | Create one Asset. An existing name returns 409. |
| PATCH | Base path | Update the fields supplied for one Asset. |
| POST | `/relocate` | Rename a Table, View, or Column, or move a Column to a different parent in the same source. |
| POST | `/archive` | Archive an Asset and retain its name and links. |
| POST | `/restore` | Restore an archived Asset. Restore a Column's parent first. |

A global name starts with the source code and `::`. For example,
`legacy_claims::manual://legacy_claims/Policies` names an unqualified Table.
`legacy_claims::manual://legacy_claims/schema/audit/Policies` names a Table in
the `audit` schema. Append `/PolicyId` for a Column. Encode each identifier
segment as UTF-8 with canonical percent escapes, such as `%2F` for a literal
slash. Names are case-sensitive. When passing the global name as an HTTP query
parameter, let the HTTP client encode the entire parameter value.

For create, send `asset_type` (`table`, `view`, or `column`) and
`global_asset_name`. A Column also requires `parent_global_asset_name`.
Description is optional for every type. Columns also accept `data_type`,
`nullable`, and a positive `ordinal_position`.

For updates and lifecycle or name changes, send the current `global_asset_name`
and the `version` returned by the last read. A stale version returns 409.
Omitted metadata fields keep their values, and explicit `null` clears an
optional field. Relocation additionally requires `new_global_asset_name` and,
for Columns, the intended `parent_global_asset_name`. Renaming a Table or View
updates its Column names atomically. Archive its Columns before archiving the
parent. All these operations preserve Asset IDs, and Asset history records the
person or Application responsible for each change.

## Run the application API regression suite

Run the socket-level HTTP suite from `server/` against a disposable local
PostgreSQL database ending in `_test`. The suite migrates fixture schemas,
signs in as a fixture administrator to issue application tokens, and runs the
API operations with separate bearer-only clients. Each tested operation checks
the current generated OpenAPI response schema. The inventory test compares the
tested operations with both the registered caller dependencies and the published
application reference. The second command exercises the equivalent `/api` mount.

```bash
DB_NAME=marketplace_app_http_test uv run pytest tests/external_applications/http_contract
DB_NAME=marketplace_app_http_test ODM_HTTP_API_PREFIX=/api uv run pytest tests/external_applications/http_contract
```

The fixture credentials include a full grant set, a read-only grant set, a single
Asset read grant, no grants, another Data Domain, and disabled, expired and
revoked credentials. A Manual Source grant is issued separately. Use the existing
development database configuration for the connection and provide a dedicated
test database. Keep destructive test runs on a shared database sequential.

The seeded catalogue check runs separately against a disposable database ending
in `_demo_test`. Start with an empty test database and run the complete demo
seed there. The check compares visible Assets, Glossaries, Products and release
YAML with database records and records timing and query counts separately from
functional assertions. Use a fresh copy of the seeded database for each run.

```bash
export DB_NAME=marketplace_app_demo_test
uv run alembic upgrade head
uv run python -m scripts.seed_demo --confirm
uv run pytest tests/external_applications/demo_http.py
```
