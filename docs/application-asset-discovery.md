# External application Asset discovery

External applications can read retained catalog Assets and their **direct**
Data Product usage through:

| Method and path | Result |
| --- | --- |
| `GET /application/assets` | Paginated Asset inventory with compact Product usage included in each item. |
| `GET /application/assets/{asset_id}` | One Asset using the same metadata and usage contract. |

Use an explicit external application bearer token. Browser sessions and external
agent tokens do not grant access. The enabled registration, current credential
and existing `data_product_get` capability are rechecked on every request.
No new registration permission or database migration is needed. Scan execution
permissions remain separate; these endpoints cannot start a scan.

## Filters and pagination

| Query parameter | Meaning |
| --- | --- |
| `source_system_id` | Restrict to one Source System. |
| `catalog_id` | Discovered catalog ID, such as the ID returned by `/application/scan-scope`. Follows retained container inventory and imported Asset containment, including descendants. This is **not** an Asset ID. |
| `parent_asset_id` | Restrict to direct `contains` children of a readable Asset. |
| `asset_type` | Exact Asset type code, for example `database`, `schema`, `table`, `view` or `column`. Other catalog types are also discoverable. |
| `search` | Literal substring search against technical or display names. |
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
