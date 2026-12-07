# External Applications

Applications can also use [read-only Asset discovery](application-asset-discovery.md)
to find retained catalog Assets in their token's Data Domain and inspect compact
direct Data Product usage, including draft reservations. These reads use the
existing Product-read capability and do not enable scanning or source management.

Applications may also receive explicit [catalog scanning permissions](application-catalog-scanning.md).
These start disabled and are managed independently of publication; they grant no
source configuration or MCP access.

The separately granted [Data Quality API](application-data-quality-api.md) reads
domain-owned Checks, Results and catalog mappings, creates application-owned Checks,
publishes their Results, and collects Soda evidence for one exact Unity Catalog
name. Its quality permissions do not enable physical metadata scanning or writes
to another provider's Checks.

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

Configuration inputs forbid extra fields, including client type, role, arbitrary
permissions and capabilities. Publication grants remain server-defined. The optional
`scan_permissions` field accepts the three metadata scanning grants and seven
independent Data Quality grants; older
clients omitting it preserve existing optional API permissions on update. An immutable
single-table discriminator and typed ORM subclasses isolate agent-specific comments,
contracts and other relationships. Application IDs cannot be used in agent CRUD or
token routes, and agent IDs cannot be used in application routes.

## Publication API boundary

Only the following REST operations admit ApplicationPrincipal:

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
records authorized for this application's assigned domain. Applications intentionally
do not gain catalogue-discovery APIs to find these values. Supply them from an
already authorized publishing configuration. For an existing acknowledged Product,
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

`0101_external_applications` follows `0100_protected_memberships` and adds one head.
It retains the physical `external_agent` / `external_agent_token` names and all
existing IDs, relationships and hashes. Existing identities default/backfill to
`external_agent`. New attribution has a separate application foreign key and a
three-way exactly-one-actor constraint. Database triggers preserve identity type
and prevent an application being stored in an agent publication actor column.
No startup schema mutation or production reset is used.

Downgrade to `0100_protected_memberships` is supported before application identities
or application attribution exist. It refuses otherwise, including tombstoned
registrations, rather than erase types or reinterpret historical publishers. Restore
a compatible backup/deploy the matching release for a lossless rollback once those
records exist. Existing agent-only data survives the supported downgrade/upgrade.

## Optional Asset description intents

Application publication remains publication-only. An omitted mapped description preserves the catalog value and requires no extra grant. Explicit set/clear requests require independent Asset metadata authority, which applications currently do not have; they receive structured HTTP 403 rather than silently ignored changes. See [the shared publication description contract](data-product-asset-descriptions.md).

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
