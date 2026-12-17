# Application relationships and lineage

External applications can read direct Asset relationships, published Business
Term relationships, Glossary relationship vocabulary and persisted technical
lineage. Applications can also maintain their own directed lineage edges using
Asset IDs or exact Qualified Names. All endpoints require an explicit application
bearer token. Existing graph reads retain exact-domain scope; writes and own-edge
receipts support the validated unassigned-owner fallback below. Existing routes remain.

Independent agents can use the same write validation through the
[MCP lineage tools](mcp.md#maintain-asset-lineage-as-an-independent-agent).
Applications and agents retain separate grants and edge ownership.

## Explicit permissions

Select permissions in Settings → External apps. New graph permissions start
disabled for both existing and new registrations; existing grants are preserved.

| Permission | Supporting grant | Read operations |
| --- | --- | --- |
| `asset_relationship_read` | `asset_read` | Direct typed relationships between readable Assets. |
| `glossary_relationship_read` | `glossary_read` | Published Business Term assertions and public Glossary relationship types. |
| `lineage_read` | `asset_read` | Bounded stored table/column data flow and this application's own lineage receipts. |

Each is independent. Basic discovery, publication, authoring, scanning or another
graph permission does not imply access. These permissions grant no relationship
maintenance, lineage ingestion, source configuration, provider calls or scan
execution. Credentials and current grants are checked on every request.

## Connect and maintain application lineage

Select `lineage_write` under Lineage → Write, with its supporting `lineage_read`
and `asset_read` grants. It starts disabled for existing and new registrations;
existing grants and presets are preserved. No human custody role, Source
configuration right or provider credential is implied.

| Method and path | Behavior |
| --- | --- |
| `PUT /application/lineage/edges` | Create or replace this application's description/transformation for one directed `data_flow` edge; return 200 and a receipt. |
| `GET /application/lineage/edges/{edge_id}` | Read this application's receipt with current endpoint scope revalidated; requires `lineage_read` and `asset_read`. |
| `DELETE /application/lineage/edges/{edge_id}` | Retract this application's edge; return 204. Other producers and retained provider observations are protected. |

Each endpoint selector accepts `asset_id`, `qualified_name`, or both. All four
source/target combinations work:

```json
{"source":{"asset_id":123},"target":{"asset_id":456}}
{"source":{"qualified_name":"finance.raw.accounts"},"target":{"asset_id":456}}
{"source":{"asset_id":123},"target":{"qualified_name":"finance.reporting.accounts"}}
{"source":{"qualified_name":"finance.raw.accounts"},"target":{"qualified_name":"finance.reporting.accounts"}}
```

Qualified Names match the stored `external_qualified_name` exactly, including
case; display names, prefixes and fuzzy matching are not identities. Add
`source_system_id` to either selector when names repeat across Sources. More
than one authorized match returns 409 instead of guessing. When ID and name
are both present, both must identify the same record; Source identity must agree
too. Numeric IDs are Asset IDs, not Source System IDs.

**Both Assets must qualify independently:** a scan-eligible, active/deprecated
Asset with an effective Data Domain must match the token's exact domain. An
explicit/effective assignment to another domain is always rejected, even when
the Data Owner has a responsibility in the token's domain. Only an Asset with
no effective domain may use an unambiguous effective Data Owner (including normal
containment inheritance) who is the domain's canonical functional owner or has
an exact-domain `steward`, `lead_data_steward` or `data_domain_owner` responsibility.
Parent/child Data Domain membership and platform administrator status alone do
not qualify. Missing/conflicting ownership or no domain link means no connection.
This never assigns a domain or changes ownership on an Asset.

Endpoints must be existing technical Tables, Views, Columns or Dataset Collections
with active types. The existing active `data_flow` definition controls permitted
type pairs and self-links; incompatible types return 422. No Asset is created
and no name is silently repaired. Relationship direction remains source → target.

The body can also supply `description` (up to 5,000 characters, default empty)
and a `transformation` with nonblank `type` and `description`, following the
existing Custom lineage contract. PUT replaces these application fields; omitted
transformation clears it. Unrelated retained metadata is preserved. The server
sets provenance and the application actor; arbitrary metadata and caller-selected
ownership fields are rejected.

Repeated identical PUTs resolve to the same edge and preserve its update time.
Changing only the selector form does not create another edge. Save the returned
edge ID and resolved Asset IDs, since Qualified Names may change. Different
descriptions are serialized and the last successful PUT replaces application
content; there is no ETag or idempotency-key contract. Reconcile an uncertain
response using the receipt or the same resolved endpoints before retrying.
Endpoint and inherited-owner scope, Source defaults, current grants and
contribution availability are rechecked under transactional locks. Updates and
audit attribution commit together.

Existing human/provider/other-application edges return 409 on PUT rather than
being adopted. Another producer's receipt is hidden with 404. Retraction returns
409 if provider observations now support the edge; it cannot erase their evidence.
Successful deletion does not delete Assets. A repeated DELETE returns 404.

The new receipt read supports the same validated owner fallback. General Asset
discovery and the existing bounded graph read keep their exact-effective-domain
filter; an unassigned endpoint therefore stays outside those projections until
it receives a domain assignment. Authorized human lineage views retain their
ordinary catalogue behavior. Connecting lineage never expands another API's scope.

Invalid credentials return 401; missing grants or paused contributions 403;
missing, foreign, excluded or unowned endpoints 404; ambiguous names, another
producer, retained evidence or transaction conflicts 409; invalid selectors or
type pairs 422. These responses use `Cache-Control: no-store`.

```bash
curl -X PUT "$BASE_URL/application/lineage/edges" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"source":{"asset_id":123},"target":{"qualified_name":"finance.reporting.accounts","source_system_id":7},"description":"Account reporting dependency"}'
```

## Endpoints

| Method and path | Result |
| --- | --- |
| `GET /application/assets/{asset_id}/relationships` | A page of direct relationships with compact source/target identities and relationship type ID/code/name. |
| `GET /application/business-terms/{term_id}/relationships` | A page of published assertions with canonical subject/object names and type ID/key/labels. |
| `GET /application/glossaries/{glossary_id}/relationship-types` | A page of relationship vocabulary for one readable public Glossary. |
| `GET /application/assets/{asset_id}/lineage` | A bounded, persisted technical data-flow graph. |

All return `Cache-Control: no-store`. Missing, foreign-domain and scan-excluded
Asset roots return 404. Missing, private, foreign-domain, unpublished, archived
or noncurrent Term roots return 404. Collection Glossaries and other concept
kinds are outside these Business Term contracts. Hidden neighboring identities
and counts are not returned.

## Direct relationships

Both relationship endpoints accept:

| Parameter | Meaning |
| --- | --- |
| `direction` | `incoming`, `outgoing` or `both` (default), relative to the selected root. |
| `relationship_type_ids` | Repeat to select any of up to 50 positive type IDs. |
| `offset` | Nonnegative, default 0. |
| `limit` | 1–100, default 25. |

Asset relationships additionally accept `relationship_type_code` (at most 100
characters) and repeated `target_asset_type_codes` (up to 50, each at most 100
characters). The latter filters the persisted **target** type even for incoming
requests. Type IDs and codes intersect when both are supplied.

Responses have `domain_id`, `items`, `total`, `offset` and `limit`. Edges are
ordered by stable relationship ID. Counts and pagination apply **after** both
endpoints' visibility filters. Unknown type filters return an empty page.

Asset endpoints must both be scan-eligible and resolve to the token's exact
effective Data Domain. Explicit/resolved Asset assignments take precedence over
Source System defaults. Enterprise Shared, Unassigned and foreign neighbors
are omitted. Compact endpoint identities include ID, technical/display name,
Asset type code and Qualified Name. Raw relationship metadata, provider payloads,
column attributes and connection settings are omitted.

Business Term endpoints must both be current, unarchived, published Business
Terms in public, ordinary Glossaries in the token's domain. Existing source
visibility rules also apply to referenced meaning. Only published assertions
are returned; proposed drafts and retired assertions remain hidden. A published
assertion awaiting retirement remains visible until retirement is published.
Names use the canonical published projection even when a separate working draft
exists. Author account IDs and working-review metadata are omitted.

Containment (`contains`) is a direct structural relationship. It supplies
context and does not imply data flow, Product membership or ownership transfer.

## Relationship vocabulary

The relationship-types endpoint accepts `search` (up to 255 characters),
`include_retired` (default false), `offset` (default 0) and `limit` (1–100,
default 50). Search is a literal, case- and accent-insensitive substring in key,
label or description, with surrounding whitespace trimmed. `%` and `_` are
literal characters. Results use stable type-ID ordering and filtered totals.

Each type includes ID, owning Glossary ID, key, label, description, inverse
label, hierarchy/cycle/self-link flags and active/retired state. Administrative
and actor account metadata is omitted. Retired vocabulary can explain retained
published assertions; selecting it does not authorize new assertions.

## Persisted technical lineage

| Parameter | Meaning |
| --- | --- |
| `direction` | `upstream`, `downstream` or `both` (default). |
| `depth` | 1–5 data-flow hops, default 3. |
| `level` | `table` (default) or `column`. |

The existing technical lineage rules apply: table-level graphs accept table,
view or dataset Collection Asset roots. A column root requires column level.
A table/view at column level starts from its readable contained columns.
Dataset Collection Assets support dataset-level lineage only. Unsupported
root kinds or level combinations return 422.

Only persisted `data_flow` relationships are traversed. There is no `provider`
query parameter: live Databricks requests, connector credential access and
provider fallback are outside this application endpoint. Reading never imports
or scans metadata.

The response preserves root identity, level, direction, requested depth, nodes,
directed edges and `truncated`. Node data contains compact Asset/type identity,
status, Source System ID, Qualified Name, distance/direction and readable
catalog/schema/table context. Arbitrary edge metadata and Source System
configuration are omitted. Source IDs confer no source-management access.

Both endpoints must pass the application boundary **inside** traversal. The
service does not traverse a hidden bridge to discover a later in-domain node.
Containment context and table-to-column root selection apply the same scope.
Cycles terminate under the existing traversal rules. Restrictions also apply
to SQL aliases, counts and pagination and are removed after the read, including
when an error interrupts it.

The existing safety limits are 500 nodes and 1,000 edges. Authorized nodes/edges
consume those limits; hidden neighbors do not. `truncated: true` means the
authorized graph was shortened by a service limit. Every response also has
`scope_limited: true` and `scope_domain_id`: even an untruncated result is only
the readable in-domain subset, not a complete enterprise impact assessment.
Missing lineage is not proof that no dependency exists.

## Examples and errors

```bash
curl --get "$BASE_URL/application/assets/123/relationships" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'direction=outgoing' --data-urlencode 'relationship_type_code=contains'

curl --get "$BASE_URL/application/business-terms/456/relationships" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'direction=both' --data-urlencode 'limit=25'

curl --get "$BASE_URL/application/assets/123/lineage" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'level=table' --data-urlencode 'direction=downstream' \
  --data-urlencode 'depth=3'
```

Use the configured API base URL (`http://localhost:8000` in local development)
and real authorized root IDs. Missing/invalid/revoked credentials return 401;
missing current grants return 403. Scope-hidden/missing roots return 404.
Invalid filters, caller-selected domains, live providers or excessive bounds
return 422. FastAPI `/docs` and `/openapi.json` are the authoritative schemas;
the Developer portal exposes the same contracts and permission requirements.
