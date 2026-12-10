# External application Asset discovery

External applications can read retained catalog Assets and their **direct**
Data Product usage through:

| Method and path | Result |
| --- | --- |
| `GET /application/assets` | Paginated Asset inventory with compact Product usage included in each item. |
| `GET /application/assets/{asset_id}` | One Asset using the same metadata and usage contract. |

Use an explicit external application bearer token. Browser sessions and external
agent tokens do not grant access. The enabled registration, current credential
and independent `asset_read` capability are rechecked on every request.
No new registration permission or database migration is needed. Scan execution
permissions remain separate; these endpoints cannot start a scan.

## Filters and pagination

| Query parameter | Meaning |
| --- | --- |
| `source_system_id` | Restrict to one Source System. |
| `catalog_id` | Discovered catalog ID, such as the ID returned by `/application/scan-scope`. Follows retained container inventory and imported Asset containment, including descendants. This is **not** an Asset ID. |
| `parent_asset_id` | Restrict to direct `contains` children of a readable Asset. |
| `asset_types` | Repeat to match any selected type, for example `asset_types=database&asset_types=schema`. Up to 20 values. If `asset_type` is also present, both filters must match. |
| `asset_type` | Exact Asset type code, for example `database`, `schema`, `table`, `view` or `column`. Other catalog types are also discoverable. |
| `search` | Literal, case- and accent-insensitive substring search against technical names, display names or descriptions. Whitespace is trimmed. |
| `qualified_name` | Exact, case-sensitive Qualified Name, including punctuation and whitespace. No prefix, approximate or cross-source identity guessing. |
| `product_usage` | `all` (default), `assigned` or `unassigned`. Assigned means a retained family claim **or direct membership**, including drafts. |
| `offset`, `limit` | Default 0 and 50; offset is nonnegative, limit is 1–100. Stable ID ordering. |

Filters combine. The token's Data Domain is authoritative; there is no
caller-selectable `domain_id`. Foreign or nonexistent filter identities yield
an empty page rather than revealing their existence. Missing, foreign-domain
and scan-excluded detail IDs all return 404.

Responses have `Cache-Control: no-store`. Pagination returns:

```json
{
  "domain_id": 10,
  "items": [],
  "total": 0,
  "offset": 0,
  "limit": 50
}
```

Totals and pagination are applied **after** effective Data Domain and scan
eligibility filtering. An Asset's explicit/resolved domain can differ from its
Source System's default. Enterprise Shared, Unassigned and foreign-domain
Assets are not included. Scan-excluded records remain hidden under the existing
catalog visibility policy.

## Asset and Product usage contract

Each item contains:

- `id`, technical `name`, `description`, `asset_type`, `qualified_name`,
  `source_system_id` and `effective_domain_id`;
- `data_owner_id` and `data_owner_since` for the **explicit** Data Owner
  assignment; null does not rule out an inherited owner;
- `status`, `scan_eligible`, `first_discovered_at`, `last_seen_at` and
  `metadata_updated_at`;
- `parents` with readable direct parent IDs, names, types and Qualified Names,
  and `parents_total`;
- `products` with direct Product entry `id`, `family_public_id`, display `name`,
  `major_version`, `environment`, `status` and `current_published_version`,
  and `products_total`;
- `family_claimed` and, when its family has an entry in the application's
  Data Domain, `claimed_family_public_id`;
- `programmatic_publication_eligible`, `publication_blockers` and
  `available_for_new_product`.

Parent and Product context is ordered by ID and capped at **20 entries of each
kind per Asset** in both list and detail. Totals count all authorized direct
parents/memberships, so totals greater than the returned list lengths explicitly
indicate omitted context. Product labels are not unique; use entry IDs and
family UUIDs. All Product lifecycle states are included, not just Published:
a draft can already reserve an Asset.

Linking a table to a Product does **not** make its columns direct Product
members. Columns may show the table under `parents` while having no `products`.
Containment is context, not evidence of publication or consumption.

`family_claimed` reports an allocation boundary, not permission to read another
Data Domain's Products. Foreign-domain Product metadata, membership counts and
family UUIDs remain hidden. An Asset can therefore be reserved while its visible
`products` is empty and `claimed_family_public_id` is null; it is not free for a
new independent family.

`programmatic_publication_eligible` is an advisory **selection** check:
the Asset must be a table, active with an active type, on an active Source
System not being deleted, and have a unique nonempty Qualified Name among
scan-eligible catalog Assets. Unavailable or non-table Assets can still be
discovered, but carry readable blockers. A claimed table may be eligible for
same-family reuse while `available_for_new_product` is false. An unclaimed
eligible table has `available_for_new_product: true`.

These are current observations, **not reservations or full publication
approval**. The publication validator remains authoritative for ownership,
family reuse, versions, schema compatibility and all other declaration rules.
Provider payloads, connection settings, credentials and full Product
declarations are never included in discovery responses.

## Engineering workflow after a scan

1. Use [catalog scanning](application-catalog-scanning.md) to submit and poll an
   authorized scan.
2. Read `/application/assets?source_system_id=...&catalog_id=...` using the
   Source System and discovered catalog IDs from the scan response.
3. Filter by `asset_type=table` and optionally `product_usage=unassigned` when
   choosing tables for a new independent Product. For a successor, inspect
   `claimed_family_public_id` and direct Product usage instead.
4. Copy the exact `qualified_name` values into the
   [application Product declaration](application-data-product-api.md), then
   validate and submit it through the checked publication workflow.

Discovery reads the **current retained inventory**, not a snapshot of one scan
job. It does not claim that every returned Asset was newly discovered by that
job, verify live provider existence, or invoke a connector. Container names
observed by a scan are not automatically imported Assets; inventory-only
containers are not fabricated as Asset results. The scan-scope endpoint remains
the way to discover authorized catalogs before scanning.

## Update descriptions and Data ownership

Two independently selected write permissions enable focused updates:

| Method and path | Required grants | Body |
| --- | --- | --- |
| `PATCH /application/assets/{asset_id}/description` | `asset_read`, `asset_metadata_write` | `{"description": "Business meaning"}` or `{"description": null}`. |
| `PATCH /application/assets/{asset_id}/ownership` | `asset_read`, `asset_ownership_write` | `{"data_owner_id": 123}` or `{"data_owner_id": null}`. |

Both start disabled for existing and new registrations. Enable them in
Settings → External apps; description access does not imply ownership access.
Each endpoint requires its named field and rejects unrelated fields. It cannot
change technical names, Qualified Names, types, domains, lifecycle or Product
membership. Manual Source technical maintenance retains its per-source grants.

Descriptions use the existing Asset editor contract: surrounding whitespace is
trimmed, at most 1,000 characters are stored, and null clears the description.
An empty or whitespace-only string becomes an empty string. These updates share
the existing field-ownership rules for steward-maintained descriptions.

Data Owner IDs refer to existing human Users. The current Asset policy does not
require that User to hold a domain responsibility or have an enabled account.
Use the [responsibility roster](application-catalogue-read-api.md#domain-responsibility-roster)
to find domain roleholders, without treating it as ownership eligibility.
Selecting the same owner preserves `data_owner_since`; replacing the owner starts
a new assignment date. Null clears only this explicit assignment, restoring the
normal nearest-ancestor `contains` inheritance. Descendants are never rewritten.

Successful updates return 200 and `Cache-Control: no-store`, with `id`,
`description`, `data_owner_id`, `data_owner_since` and `updated_at`. User email,
username and account flags are omitted. The ordinary Asset list/detail reads now
also include the explicit owner ID and assignment date.

The current credential and field permission are rechecked under lock. Missing,
foreign-domain and scan-excluded Assets all return 404. Missing Users return 404;
invalid bodies return 422; absent/invalid credentials return 401 and missing
grants return 403. Persistence conflicts return 409. Source-first locking serializes
edits with source maintenance; no new optimistic version contract is introduced.
Application-wide or domain catalogue contribution pauses also block these writes
with `DOMAIN_CONTRIBUTION_DISABLED`, without removing authorized read access.

Asset values, previous-state history and audit attribution commit together.
The actor is the External application, with no human impersonation. Repeating
the same value still requires permission but creates no additional semantic
history entry. This API edits the live catalogue; it does not publish Products,
rewrite historical declarations or enable description intents in publication APIs.

```bash
curl --request PATCH "$BASE_URL/application/assets/123/description" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"description":"Customer account identifiers used for reconciliation."}'

curl --request PATCH "$BASE_URL/application/assets/123/ownership" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"data_owner_id":456}'
```

Replace the example IDs with an authorized Asset ID and an existing User ID.
