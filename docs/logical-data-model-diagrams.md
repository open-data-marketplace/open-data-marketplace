# Logical Data Model diagrams

The authenticated diagram endpoint returns the published Logical Data Model as
a bounded graph projection:

```text
GET /logical-data-models/{logical_data_model_id}/diagram
GET /logical-data-models/{logical_data_model_id}/diagram?include_external=true
```

Only published models, Entities, Attributes, Logical Data Types and Logical
Relationships are exposed. A missing, draft or retired model returns `404`.
Unpublished external endpoints are omitted, their names and identifiers are not
returned, and a generic completeness warning explains that part of the graph
was excluded.

By default, the response scope is `model`: it includes the selected model's
published Entity nodes and Attribute details. A cross-model relationship is
represented by a boundary reference that identifies its internal Entity and
the published external Entity, but does not include external Attributes or a
dangling edge. With `include_external=true`, directly connected published
external Entities and their Attributes are included, and cross-model
relationships become edges. This is a one-hop expansion; the endpoint does not
recursively traverse a related model's other relationships.

Entity and Attribute ordering is stable: explicit ordinals come first, followed
by names and database IDs as tie-breakers. Node IDs use `entity:{id}`. Entity
relationship IDs use `relationship:{id}`; each explicit Attribute pair gets
`relationship:{id}:pair:{pair_id}`. These IDs are stable for the persisted
records and can be used as Vue Flow node and edge IDs.
Each Attribute exposes a stable `handle_id` of `attribute:{id}`. Attribute-pair
edges set `source_handle` and `target_handle` to the corresponding Attribute
handles, allowing a client to connect edges to rows inside an Entity node.
Entity-only edges have null handles. The model metadata, including related
models, reports its publication `status`.

Edges are directed from the stored source Entity to the stored target Entity.
`source_cardinality` describes how many source instances may correspond to one
target instance; `target_cardinality` describes how many target instances may
correspond to one source instance. `UNSPECIFIED` is returned as `null`. Numeric
minimum and maximum values are supplied when known. A null maximum alone does
not mean unbounded: `maximum_is_unbounded` is true only for `ZERO_OR_MANY` and
`ONE_OR_MANY`. `MANY` retains its stored value with unknown numeric bounds and
`maximum_is_unbounded=false`. The stored enum value is retained so adapters do
not need to infer meaning from a label.

An edge without Attribute endpoints represents an Entity-level relationship.
An edge with both Attribute endpoints comes from one persisted
`LogicalRelationshipAttributePair`; composite relationships therefore produce
one edge per ordered Attribute pair. Self-relationships remain directed
self-edges. Organizational relationships between model containers are not
entity relationships and are not included.

The Attribute `data_type` field preserves the declared type text and its
`length`, `precision` and `scale` remain available separately. `display_type`
adds those stored dimensions only when the declaration does not already contain
them; it does not guess a type when the declaration is missing. A published,
same-model Logical Data Type is returned separately when the Attribute points
to one. Unknown and unpublished type references are not inferred or exposed.

For example, Attribute-level links can be represented as:

```text
Party.party_id -> Policy.policyholder_id
Policy.policy_id -> Claim.policy_id
Claim.claim_id -> ClaimPayment.claim_id
```

These are illustrative mappings, not claims that the current demo seed already
stores those exact pairs. Real diagram endpoints are resolved from persisted
Logical Attribute IDs, not from names or codes. The returned `summary` gives
the selected model's published Entity and Attribute counts and the returned
node, Attribute, edge and boundary-reference counts. `completeness.scope`
clarifies whether the response is model-only or one-hop; an incomplete response
includes sanitized warning codes and messages.

The API has fixed ceilings of 250 Entity nodes, 5,000 published Attributes and
2,000 relationships/edges. It returns `413` rather than silently truncating a
diagram. Queries are bulk-loaded with stable ordering; no server-side layout
library or graph-position calculation is involved. A client adapter can pass
nodes and edges to Vue Flow and use ELK for layout without changing the API's
stored direction, endpoint cardinalities or Attribute-pair semantics.

## Entities and model-wide Attributes

Entity and Attribute detail tables use the same typography hierarchy as model
browsing: caption-sized table text, small linked names, and badge-sized secondary
codes and qualified names. Page headings, definitions and sidebar facts retain
the shared detail-page typography.

The catalogue's **Browse entities** action opens
`/#logical-data-models/{logical_data_model_id}/entities`. Entities, the diagram,
and Attributes share one compact model header and tab strip. The header's status
and published Entity/Attribute totals are model-wide and do not change with search.
No diagram payload or per-Entity Attribute requests are needed for this overview.

`GET /logical-data-models/{logical_data_model_id}/entities` now includes model
`status`, `entity_count` and `attribute_count`, plus
`primary_identifier_attribute_count` and `foreign_identifier_attribute_count` on
each Entity. Identifier summaries count published Attributes carrying each flag,
**not keys**: an Attribute carrying both flags contributes to both counts.
Empty Entities have measured zero counts; missing client counts remain unavailable.
Counts are aggregated independently, without join multiplication or per-row queries.

The 250 ms debounced search runs on the server across all published Entities'
names, codes and definitions (case-insensitive literal substring, not wildcards).
The list uses 25-row server pages, ordered by ordinal (nulls last), name and stable
ID. Search resets pagination; `q` and `offset` are retained in the hash query.
Superseded requests are cancelled and ignored, including during the debounce.
Loading, no matches, empty models, unavailable parents, authorization errors and
recoverable API failures have explicit states. Wide tables scroll locally on
narrow screens.

Both an Entity's name and **View attributes** open
`/#logical-data-models/{logical_data_model_id}/attributes?entity={logical_entity_id}`.
These links select the Entity and start on the first Attribute page. Opening the
Attributes tab directly, without `entity`, browses the complete published model.
The existing per-Entity API remains supported and now shares canonical datatype
serialization with the model-wide API, diagram and DBML projection.

### Attribute filters and API

```text
GET /logical-data-models/{logical_data_model_id}/attributes
    ?search=policy&entity_id=123&identifier=primary&offset=0&limit=10
```

Only published models, Entities and Attributes are visible to signed-in readers.
An inaccessible or wrong-model selected Entity returns `404`, never an unscoped
list. Invalid parameters return `422`. `identifier` is a validated enum:

- `all`: no identifier restriction.
- `primary`: primary flag true, including dual-designated Attributes.
- `foreign`: foreign flag true, including dual-designated Attributes.
- `both`: both flags true.
- `none`: both flags explicitly false.

Flags are non-null persisted booleans. No designation is inferred from names,
relationships or key groups. Mandatory means technical requiredness; functional
requiredness is separately labeled in the supporting tooltip.

Search uses the same case-insensitive, literal name/code/definition substring
matching as Entities. Search, Entity and identifier filters combine with AND;
rows and filtered totals use identical predicates. Header counts always describe
the whole published model. A response includes model context, `selected_entity`
(or null), containing Entity identity on every Attribute, structured datatype
dimensions and canonical `display_type`, flags and standard paging fields.

Model-wide ordering groups by the established Entity order (ordinal, name, ID),
then Attribute ordinal and stable ID. A selected Entity uses only Attribute
ordinal and ID. Missing ordinals sort last at both levels; Attribute names do
not reorder equal ordinals. Datatype display preserves stored declarations and
dimensions without inference. Published reusable type references must belong
to the same model.

The client uses ten-row server pages (API maximum 100), with `q`, `entity`,
`identifier` and `offset` in the hash query. Filters reset the offset; Reset
clears all controls. The 250 ms search debounce immediately cancels stale reads.
URL state restores on refresh and browser history follows existing replace-state
browsing conventions. The Entity picker independently searches and paginates
the model's full Entity collection, 25 options at a time; codes disambiguate names.
No full diagram or per-Entity Attribute fan-out is loaded.

Queries are bounded: four SELECTs per unscoped page, five with Entity validation,
independent of the number of returned Attributes. Counts have no relationship
join multiplication. The shared table scrolls locally on narrow viewports.
Truncated definitions expose the full text on keyboard focus as well as native
hover text. Unknown runtime flags and types remain unknown, not optional or
un-designated by coercion.

## Read-only ERD workspace

The authenticated client route is
`/#logical-data-models/{logical_data_model_id}/diagram`. The Entity browser's
**Entity relationship diagram** link opens the same selected model; **Entities**
returns to its Entity list, and the breadcrumb returns to the model catalogue.
The workspace consumes the default, model-only endpoint above. Cross-model
boundary references and API completeness warnings remain visible, without
inventing external cards or Attribute mappings.

The client uses generated OpenAPI types. Regenerate the diagram contracts from
the running local API with:

```bash
cd client
node scripts/generate-logical-diagram-types.mjs
```

Vue Flow renders Entity cards in the API's Attribute order. A `ResizeObserver`
measures actual card dimensions and Attribute row centers after fonts load.
Those fixed, directional ports feed a worker-based ELK layered, orthogonal
initial layout. Attribute-pair edges connect their persisted rows; unmapped
Entity-level relationships use separate square ports. Composite pairs remain
separate edges with shared relationship selection and one visible label.
Unknown cardinalities are not guessed.

Users can pan, zoom, fit the graph, navigate the minimap with a click or arrow
keys, move Entity cards, and select relationships to highlight their mapped
rows. Drag routing avoids card interiors and moves labels into clear space when
a corridor narrows. Overlapping cards can prevent routing; the explicit error's
**Retry diagram layout** action restores the automatic arrangement. Positions
and selections are session-local and never update catalogue records.

The automatic arrangement follows graph topology rather than hard-coded model
coordinates. Diagrams open at 100% zoom from the graph's top-left bounds so Attribute
names remain readable without clipping preceding Entities when catalogue order
starts in the middle of the network. The graph stays below the canvas guidance.
Small diagrams remain horizontally centered. **Fit to view** shows the whole network; **Readable view**
restores the initial positioning after zooming out. Pan, zoom and the Entities and
Attributes views remain available for inspecting the rest of a model. The minimap uses a
local SVG implementation because a Vue Flow minimap package is not installed.

**Export** opens the shared actions menu with **DBML (.dbml)** as its first format.
There is no Auto layout button, layout-mode selector,
Attribute overview tab, or graph editing capability. Loading, empty, access,
not-found, size-limit, API, contract and layout errors have explicit UI states;
Retry does not replace failed data with mock Entities.

## DBML download

```text
GET /logical-data-models/{logical_data_model_id}/exports/dbml
GET /logical-data-models/{logical_data_model_id}/exports/dbml?include_external=true
```

The endpoint uses the same browser-session authentication and published-only
semantic loading as the diagram API. It does not serialize Vue Flow state.
The existing MySQL request transaction must use `REPEATABLE READ`, keeping the
model, Attributes and relationship pairs in one consistent snapshot; deployments
using another isolation level receive `503` rather than an inconsistent export.
No catalogue writes, export records or temporary files are created.

Success returns UTF-8 `text/plain`, `Cache-Control: no-store`, and an attachment
filename with a sanitized ASCII fallback and RFC 5987 UTF-8 name. Unknown or
unpublished models return `404`; invalid ownership or ambiguous composite pair
ordering returns `409`; bounds return `413`. Unexpected failures use the
application's sanitized error handling, never a successful partial attachment.

### Mapping and explicit limitations

The file includes a Project note containing the model identity, version and
description, with an explicit logical-not-physical-design disclaimer. Model codes
become schema names, Entity codes become tables, and Attribute codes become
columns. Invalid codes fall back to sanitized names; collisions use stable
persisted-identity suffixes. All exported names are quoted. Display names,
original codes and definitions remain in notes.

Stored type declarations retain their length/precision/scale. An available
published Logical Data Type name may supply a logical type when no declaration
exists; its name, code and base type are also noted. Truly unknown types use the
parser-valid custom type `UNKNOWN`, with a warning and stored dimensions in notes.
No type is inferred from an Attribute name.

Only the technical mandatory flag emits `not null`. Functional mandatory and
identifier flags remain explicit notes. One primary-identifier flag may emit
`pk`. There is currently **no persisted identifier-group model**, so multiple
primary flags are ambiguous: no composite or competing PK constraints are
invented. No unique constraints are inferred from foreign-identifier flags.

Persisted, ordered Attribute pairs become one Ref per logical relationship,
including composite references and self-references. Known multiplicities map to
`<`, `>`, `-` or `<>`, retaining stored source/target direction and exact endpoint
cardinalities in comments. No Attribute nullability is changed to simulate
relationship optionality. Unknown cardinality and Entity-only relationships stay
in comments with warnings, not guessed Refs. The official parser forbids multiple
Refs over identical endpoints: the first is emitted, while additional logical
relationships retain their own comments and an explicit omission warning.
No junction Entity is synthesized.

DBML requires a column in every Table. Entities without published Attributes
remain in comments with an omission warning, never a synthetic column. A hidden
member of a composite mapping excludes that entire relationship rather than
exporting a misleading subset. Invalid mappings instead fail the whole export.

Default scope includes the selected model only. Authorized crossing relationships
are described as omitted; no external Ref dangles. `include_external=true`
includes directly connected published Entities and their Attributes in either
direction, qualified by model schema, without recursive expansion. Hidden names,
identifiers and counts are not included in omission warnings.

The warning section appears near the start of every file. Escaping is centralized
for quoted text and comments, including newlines, quotes, backslashes, control
characters and declaration-like descriptions. Output order is stable, with no
changing generation timestamp. This is intentionally a **lossy logical
projection**, not a physical database migration or SQL specification.

### Controls and limits

The Export menu uses the shared keyboard/outside-click actions menu. The current
semantic scope, not pan/zoom/selection/drag state, determines export scope.
Preparing a download disables duplicate exports. API errors use the existing
inline alert pattern. The authenticated client validates errors and content type
before creating a Blob, uses the server filename, and releases its object URL.
Navigation/unmount aborts outstanding exports and prevents stale-model downloads.

Operators may configure validated `LOGICAL_DBML_` settings:

| Suffix | Default | Supported range |
| --- | --- | --- |
| `MAX_ENTITIES` | 250 | 1–250 |
| `MAX_ATTRIBUTES` | 5000 | 1–5000 |
| `MAX_RELATIONSHIPS` | 2000 | 1–2000 relationship/pair entries |
| `MAX_OUTPUT_BYTES` | 8388608 | 1024–33554432 UTF-8 bytes |
| `ALLOW_EXTERNAL` | true | boolean; false rejects expansion with 422 |

Shared loader ceilings apply before serialization. Queries are bulk-loaded,
independent of Attribute count. Output limits reject the export, never truncate it.

### Parser validation

Tests use the maintained official `@dbml/core` 11 parser (`dbmlv2`) to assert
resolved tables, columns, key settings and composite reference endpoints.
It is a client **development dependency only**; Node is not required by FastAPI
at runtime. Backend CI installs the locked validator before running Pytest.
For local backend parser tests:

```bash
cd client && npm ci
cd ../server && uv run pytest tests/logical_data_models/test_logical_dbml_export.py
```

To validate a downloaded file locally:

```bash
cd client
node scripts/validate-dbml.mjs /path/to/model.dbml
```

Syntax follows the [official DBML documentation](https://dbml.dbdiagram.io/docs/).
