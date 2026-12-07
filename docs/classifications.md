# Confidentiality classifications

[Marketplace guide](README.md) → Confidentiality classifications

Marketplace calculates confidentiality from direct assignments and a small set
of one-way inheritance rules. The backend is authoritative: the UI displays
the result rather than calculating a separate classification.

Classifications are governance metadata. They do not grant or revoke access to
source data, replace access approval, or indicate data quality. CDE criticality
and confidentiality are separate assessments.

## Browse classified content

Open **Governance**, then select **Explore confidentiality classifications**.
You can also follow a linked classification badge on a Data Asset, CDE or Data
Product to open that level's detail page.

The shared Classifications hero uses an original, text-free illustration of layered
confidentiality boundaries around data. It is decorative, not an access-control
indicator; the four definitions and their effective counts remain authoritative.

![Classification overview with the four fixed confidentiality levels and their current accessible entity counts.](screenshots/classifications-overview.png)

_The overview displays current effective counts. The four definitions are fixed;
there are no controls for creating, renaming or reordering classification levels._

Select a level to see its classified content. Use **All** for grouped previews,
the content-type tabs or **View all** for a paginated type-specific list, and
the sidebar to search or filter the complete result set. Available filters
include Data Asset type, Data Domain, Source System and Owner.

Classification detail content uses the same centered, capped width as Glossary
and Tag detail pages on wide screens, while continuing to fit smaller viewports.

![Confidential classification detail page with grouped Assets, Products, CDEs and Tags and the classification view filters.](screenshots/classification-detail.png)

The **Classification view** selector distinguishes two questions:

| View                     | What appears                                                                                    |
| ------------------------ | ----------------------------------------------------------------------------------------------- |
| Effective classification | Entities whose highest applicable level equals the selected level                               |
| Direct assignments       | Entities directly assigned that level, even when inheritance makes their effective level higher |

Use **Effective source** to select **Direct contributes** or **Inherited
contributes** at the winning level. Both can apply when direct and inherited
sources tie. Result rows keep their actual effective badge visible and link to
the existing entity detail page. Counts and facets respect read permissions.

## Read an entity's Classification card

Data Assets, CDEs and Data Products show a **Data classification** card in their
detail information column. A Tag's classification appears near its detail header.

![Customer key column with direct classification Not assigned and effective Confidential inherited from the Personal Data Tag.](screenshots/classification-inheritance.png)

_This customer_key column has no direct classification but is effectively Confidential because of its Personal Data Tag. The highest applicable inherited level wins._

Read **Effective classification** for the current outcome and **Direct
classification** for the assignment made on this particular entity. **Not
assigned** means there is no direct assignment; an inherited level may still
apply. **Unclassified** means neither a direct nor an inherited level applies.

Select **View inheritance** to expand the returned source paths, and follow a
source link to inspect its record. The card shows the highest-ranked sources;
lower-ranked inherited sources do not appear in that explanation. Some source
identities may be hidden by your read permissions without reducing the effective
level. The [inheritance rules](#the-five-inheritance-rules) below explain the
supported directions and namespace boundaries.

Public browsing also shows inheritance source names and paths when every record
on the path is publicly readable. CDE source labels use the published Business
Term wording. Unpublished or private paths remain hidden without lowering the
effective classification. A direct or Unclassified result without inheritance
does not show a hidden-source warning.

## Assign, change or remove a direct classification

Only administrators have **Manage classification**. Other users can read the
classification information available within their existing catalogue scope.

1. Open **Manage classification** on the entity's Classification card.
2. Review its current effective level and direct assignment.
3. Select one of the four levels and wait for **Impact preview** to finish.
4. Review the affected entities. A zero-change result means the proposal would not change any effective level, possibly because another source already determines it.
5. Select **Save classification** to apply the direct assignment, or **Cancel** to leave it unchanged.

![Manage classification dialog showing the current effective level, four direct assignment choices, inheritance controls and impact preview.](screenshots/classification-management.png)

_The screenshot shows the dialog before any direct level is selected. Opening the dialog or choosing an option does not itself save an assignment._

To remove the current direct assignment, select **Remove direct classification**,
review the removal preview, then select **Confirm removal**. This removes only
the assignment; the entity and remaining inherited classifications stay in place.

A failed or conflicting save does not silently replace a newer assignment. Review
the message and use **Reload classification** to load the current saved decision before retrying. Classification
previews compare effective outcomes; a current propagation footprint can be larger
than the set that would change. See [Preview versus current propagation](#preview-versus-current-propagation).

## Levels and assignments

| Code                  | Display name        | Rank |
| --------------------- | ------------------- | ---- |
| `PUBLIC`              | Public              | 1    |
| `INTERNAL`            | Internal            | 2    |
| `CONFIDENTIAL`        | Confidential        | 3    |
| `HIGHLY_CONFIDENTIAL` | Highly Confidential | 4    |

These four definitions are fixed application reference data. Administrators can
assign a level to a Data Asset, CDE, Data Product or Tag. Each entity has at most
one **direct assignment**, protected by optimistic concurrency. Business Terms,
Glossaries and Use Cases are not classification targets.

The **effective classification** is the highest rank from the entity's direct
assignment and every applicable inherited assignment. A direct assignment does
not override a more restrictive inherited level. No applicable assignment means
**Unclassified**, not Public. Unclassified is calculated; there is no fifth
classification record.

## The five inheritance rules

| Rule | Source         | Existing relationship used                                                                    | Receivers                                                         |
| ---- | -------------- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| 1    | Database Asset | Downward `contains` hierarchy                                                                 | Descendant tables and columns                                     |
| 2    | Table Asset    | Downward `contains` hierarchy                                                                 | Contained columns                                                 |
| 3    | CDE            | Its Business Term's published Product links, then those published Products' Asset memberships | Mapped Assets; mapped databases/tables continue through rules 1–2 |
| 4    | Data Product   | Product-to-Asset membership                                                                   | Linked Assets; linked databases/tables continue through rules 1–2 |
| 5    | Tag            | Direct Tag assignments to Assets, CDEs and Products                                           | Those entities, followed by their applicable rules above          |

```mermaid
flowchart LR
    Tag --> CDE
    Tag --> Product[Data Product]
    Tag --> Asset[Data Asset]
    CDE -->|published semantic mapping lookup| Asset
    Product -->|Asset membership| Asset
    Asset -->|database/table containment only| Descendants[Descendant tables / columns]
```

The arrows show classification propagation. Rule 3's semantic lookup is
explained below; it does not classify the lookup's Business Term or Product.

### Database and table containment

Only the structural `contains` relationship conveys inheritance. Lineage,
`related_to`, shared Source Systems and other graph edges do not.

The resolver can cross namespace/view context in this downward order:
`database → catalog → schema → table/view → column`. Intermediate levels may
be absent. A database-to-schema-to-table-to-column path therefore conveys the
database's classification to the table and column. Multiple valid ancestors
contribute; there is no nearest-parent override.

**Catalogs, schemas and views are not additional inheritance origins or
database/table inheritance receivers.** They can have their own direct or
Tag-derived label because they are Assets. That label stays on the namespace
or view; it does not flow to its descendants. A database label can still cross
that namespace/view to reach tables or columns. For example, directly labeling
a Unity Catalog catalog Confidential does not label all its tables; classify
the relevant tables, Products, CDEs or Tags instead.

Invalid upward edges and equal-level containment do not propagate. Existing
structural edges remain meaningful when the relationship type is deactivated;
deactivation prevents new use rather than deleting established relationships.

### CDE-to-Asset mapping: the current integration boundary

The actual lookup is:

```text
CDE.business_term_id
  → published Business Term ↔ Data Product association
  → published Data Product
  → its linked, non-archived Data Assets
```

“Published” on the first association means the Product-Term link has
`state=published`; a draft or retired association does not qualify. The Product
must also have `status=published`. This reuses the CDE related-Assets service.
There is no independent physical Business Term-to-column mapping table.

The Product and Term identify the receiving Assets. They do **not** inherit the
CDE's classification in this lookup. If a mapped Asset is only a column, its
parent table and sibling columns do not inherit from it. A mapped database or
table does convey its applicable level to descendants through containment.

Enterprise and domain CDE designations remain independent assignment targets.
Designations sharing a Term can contribute to the same mapped Assets; the
highest rank wins. CDE domain scope governs its management permissions and
does not add a new domain-based propagation rule or inheritance direction.

### Tags and Products

A Tag assignment must point directly to a supported receiver. Tagging a
Business Term, Glossary or Use Case does not classify that entity or its
related Assets. Tags do not classify other Tags through shared membership.

These transitive paths are supported:

- Tag → Asset → descendant tables/columns, when the receiving Asset is a database/table.
- Tag → CDE → mapped Asset → descendants, subject to the published semantic mapping.
- Tag → Product → linked Asset → descendants, subject to Asset containment.

Inheritance is never reversed: a sensitive Asset does not classify its Product,
CDE, parent table, Source System, siblings or Tags.

Direct Product-to-Asset propagation does not require a published Product; the
publication requirement above belongs specifically to the CDE semantic lookup.
CDE retirement and Tag inactivation do not remove their existing direct labels
or associations. To remove a classification path, remove its direct assignment
or qualifying relationship. Archived Assets are excluded from discovery; a
historical detail read can still resolve their classification. The CDE semantic
lookup additionally excludes archived mapped Assets.

## Precedence, ties and relationship changes

Suppose a column has all of these applicable sources:

| Source                     | Level               | Rank |
| -------------------------- | ------------------- | ---- |
| Column's direct assignment | Internal            | 2    |
| Containing database        | Confidential        | 3    |
| Tag on its Product         | Highly Confidential | 4    |

Its effective level is **Highly Confidential**. Removing the Tag-to-Product
assignment exposes **Confidential**. Removing the remaining database path
exposes its direct **Internal** label. Removing that assignment leaves it
**Unclassified**, provided no other source applies. Assigning direct Public
never suppresses a higher inherited level.

Equal highest-ranked sources all contribute. Multiple routes from the same
origin count as one source, and discovery counts the entity once. Removing one
route changes nothing if another valid route from that origin remains.

Effective levels are not stored or cached. After a committed relationship or
assignment change, the next request calculates from the current graph. No
background propagation job is required. Removing an assignment never deletes
the target entity or its unrelated relationships.

## Understanding the API result

`GET /api/classifications/effective/{target_type}/{target_id}` and the batch
endpoint return:

- `direct_classification`: the saved direct level, or `null` when not assigned.
- `effective_classification`: the highest applicable level, including `UNCLASSIFIED` with `rank: null`.
- `is_inherited`: whether an inherited source contributes at the winning rank. A lower inherited source alone does not make this flag true.
- `inherited_from`: highest-ranked inherited origins and their supported target paths.
- `sources_redacted`: some winning paths were hidden by read authorization.
- `sources_truncated`: the explanation exceeded its source limit.

Explanations show one deterministic shortest supported path per origin, up to
100 origins. These are classification paths, not a complete physical lineage
trace: containment can be compressed, and the Term/Product lookup intermediates
in a CDE-to-Asset edge are not classification receivers in its path.

Lower-ranked inherited sources are not listed in `inherited_from`. A direct
assignment can therefore differ from the effective label without indicating
an error. Inaccessible sources still contribute their restriction, but their
names and paths are redacted. Source redaction never lowers the effective rank.

The Classification Detail page defaults to entities whose **effective** level
equals the selected level. Its direct-assignment mode is separate and can show
an entity with a higher effective label. Origin filters select whether a direct
or inherited source contributes at the winning rank; both may apply in a tie.

## Preview versus current propagation

`POST /api/classifications/impact-preview` is an administrator-only, read-only
comparison. Supply a target and `classification_id`; use `null` to preview
removal of its direct assignment. It reports only entities whose **effective
level would change**, including the starting target if applicable. Other
inherited sources are included in both calculations. Samples are bounded and
deduplicated, and no assignments or audit receipts are written.

`GET /api/classifications/propagation/{target_type}/{target_id}` instead reports
the current unique downstream footprint, excluding the starting target. It is
empty when the starting entity is Unclassified. Reachable descendants may
already have a higher effective label: this is a count of applicable paths,
not the number whose winning level would change.

See the [backend API reference](../server/README.md#confidentiality-api-and-dynamic-inheritance)
for assignment, batch, preview, discovery and concurrency examples.
