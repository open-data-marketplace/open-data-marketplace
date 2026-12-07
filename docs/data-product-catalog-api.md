# Data Product catalogue discovery

The redesigned `#products` overview uses `GET /data-products/discovery`
(`/api/data-products/discovery` through the client proxy). Anonymous public
browsing uses the existing `/public/data-products/discovery` adapter. FastAPI's
OpenAPI schema remains the request/response contract; regenerate the client with
`npm run generate:data-product-discovery-types` and a running API, or the generator's existing
`OPENAPI_SCHEMA_PATH` option for an exported schema.

## Scope, counts and pagination

Existing search, domain, lifecycle, type, certification, quality, ownership, tag,
sort, offset and limit parameters remain supported. New parameters are:

| Parameter | Values / meaning |
| --- | --- |
| `publication_methods` | Repeated `steward_ui` / `programmatic` creation methods. Unknown creation evidence is excluded when filtering by method. |
| `classifications` | Repeated `UNCLASSIFIED`, `PUBLIC`, `INTERNAL`, `CONFIDENTIAL`, `HIGHLY_CONFIDENTIAL`; uses the shared effective-classification engine. |
| `version_scope` | `all` (default) or `latest_published`. |
| `grouped` | Boolean, default `false`; changes pagination units, not matching criteria. |

`latest_published` first selects the numerically highest **visible** major with
publication history (`current_published_version`), separately for each stable
family ID and environment. It then applies search and ordinary row filters.
A working successor does not suppress the last published major. A Contained or
Retired major with a published release remains eligible; selecting Status
Published can therefore exclude that family's selected major. The query never
falls back to an older major because the selected major fails a filter.
Hidden higher majors never suppress visible entries or contribute to counts.

The response includes:

| Field | Contract |
| --- | --- |
| `items` | Matching product entries, each preserving its own identity, owner, lifecycle, quality, release and actions. YAML content is absent. |
| `total` | Matching entries before pagination. |
| `family_count` | Distinct matching `(family_id, environment)` groups before pagination. |
| `summary.entries` | Same matching-entry count as `total`, not immutable minor/patch release rows. |
| `summary.published` | Matching entries whose **current lifecycle** is Published. |
| `summary.steward_created` / `programmatic_created` | Matching entries with recorded creation-route evidence, including unpublished entries. Unknown routes are not assigned to either method. |
| `groups` | In grouped mode, the selected complete matching families: family ID, environment, presentation label, matching-entry count. No aggregate owner, status or quality. |
| `pagination_total` | `total` ungrouped; `family_count` grouped. |
| `pagination_unit` | `entries` or `families`. `offset` and `limit` use this unit. |
| `catalogue_total`, `facets`, `quality_counts` | Existing catalogue/facet contracts retained. Quality counts exclude the quality selection; these are filter-option counts, not the four filtered summary metrics. |

Grouped pages never split a family. Child entries sort by numeric major descending
with an ID tie-breaker. Families follow the first matching entry in the requested
stable sort; ungrouped entry sorts retain their existing ID tie-breakers. Equal
names do not merge independent families. Asset/release/owner joins do not multiply
entry or summary counts.

## Row metadata and declarations

Rows add `environment`, `asset_count`, an optional readable `predecessor` summary,
`classification_code`, `current_release_id`, `declaration_available`, and
`can_view_declaration`, `can_edit`, `can_delete`, `can_create_major` affordances.
Unreadable predecessor IDs and unverified nested predecessor references are redacted,
so a hidden link is not disclosed as raw metadata.
The backend checks authorization again when an action executes; stale list
capabilities do not authorize a write. Published history suppresses Delete;
known consumer/predecessor dependencies also suppress it.

`current_published_version` is the stored published semantic version.
`proposed_version` is explicitly labelled as proposed and never shown as a
published version. Missing release evidence on a Published entry is **Unavailable**,
not an unpublished declaration. For an unpublished entry, declaration availability
is null and the disabled control explains that publishing creates formal ODPS.
Authorized Contained/Retired entries keep their stored declarations accessible.

Creation method is distinct from a release's channel. The current model records
UI versus programmatic creation, but not an exact API-versus-MCP creation channel.
Rows therefore say **Created via UI** or **Created via API / MCP** only when creation
method evidence is known. They do not relabel the latest release's channel as
creation provenance. Publication badges reuse **Steward-published** and
**Engineering-published**; current lifecycle is displayed separately.

The existing publication-detail and release YAML endpoints are called only after
selecting a row's declaration action. The release-aware viewer keeps immutable
history, generated provenance, original submitted YAML and its existing error,
copy and download behavior. No YAML is prefetched with the list and no historical
artifact is regenerated by browsing.

## Quality and performance

The shared Data Quality service supplies scores, RAG and assessed/total asset
counts. The table labels this coverage **assets assessed**, not assets monitored
or check coverage. It does not derive score thresholds. A zero eligible-asset
population has no misleading percentage; absent assessments say Not assessed.

Scalar release availability, membership counts, readable predecessors and action
context are loaded in bulk. Effective classifications use the existing batched
inheritance engine. There are no row-detail, row-capability or row-YAML requests
while the table loads. The existing quality discovery service evaluates the
matching candidate population before quality sorting/filtering; this is batched
work, not constant-cost pagination. Very large complete families necessarily
return all their matching children on a grouped page. No schema or index change
is introduced by this redesign.

## Hierarchical Domain filter

The shared catalogue Domain filter uses the existing Domain `parent_domain_id`
relationship, loaded once per mounted Product overview through the paginated
Domain API. It does not infer hierarchy from names or change the Domain overview's
root-only listing. Anonymous browsing retains the existing public Domain projection.

Parent branches initially appear collapsed. Disclosure is independent of selection.
Rows use compact 32px spacing, retaining 44px targets for coarse-pointer devices.
Selecting a parent selects its own ID and all enabled descendants; partial branches
expose native indeterminate checkboxes. Selecting every selectable child also includes
the parent, so Products assigned directly to that parent are included. Disabled
options do not prevent enabled parents from becoming fully selected. Search includes
ancestor paths and temporarily exposes matching branches without changing selection
or the expansion state restored when search clears.

Apply emits deduplicated IDs in stable tree order, including selected parent IDs
and descendants. The existing repeated `domain_ids` API filter remains an explicit
OR over these IDs; no recursive backend semantics are introduced. Existing bookmarks
containing only a parent ID still request that explicit scope until the user applies
a different selection. Clear affects only the draft; cancellation discards it.

Product facet counts remain catalogue-wide, rather than following other applied
filters. Each Product entry has exactly one required `domain_id`, so its direct
facet buckets are disjoint. A parent's displayed count adds its direct bucket and
all descendant buckets once; this equals the distinct Product scope without adding
an aggregation endpoint. Counts describe major-version entries, not families.

`MarketplaceFilterBar` passes an optional `mode: 'flat' | 'tree'` to `FilterDropdown`
(default `flat`). Tree options retain string `value`, `label` and optional `count`,
and add optional `parentValue` and `disabled`. Counts supplied to tree mode must
already describe each node's complete scope; the generic tree never sums arbitrary
facets. Existing `modelValue`, `open`, `update:modelValue`, `update:open` and
immediate-versus-Apply contracts are unchanged. The Use Case Domain filter also
uses tree mode without inventing counts that its existing API does not provide.
Invalid parent references are detached and a visible warning appears in the dropdown.

## Browser state

Existing hash-route/session return-state handling persists `q`, `domain`, `status`,
`type`, `certification`, `quality`, `mine`, `sort`, `page`, plus `method`,
`classification`, `version` and `grouped`. Changed criteria/sort/scope reset the
page. Search retains debounce/cancellation and stale-response protection.
Clear all resets search/filter criteria while retaining version/grouping display
choices and personal columns. Column preferences use the browser key
`marketplace.products.columns`; product identity and authorized actions remain
available. Enabled optional columns use a contained table scroller.
