# Design principles: Data Products

Catalogue, product cards, trust, publication, release viewers and membership controls.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Data Products catalogue

The `#products` overview follows the attached Data Products mockup: compact existing
product artwork and integrated breadcrumb, title **Data products**, subtitle
**Discover governed data products and their published contracts.**, four horizontal
summary metrics, separate white bordered search/filter panel, results toolbar,
rounded semantic table and pagination below. Preserve existing global navigation,
subject icon identity, Ask AI, authorized creation and the shared light/dark tokens.
The existing product accent token records NN orange `#EA650D`; do not recolor
classification, certification or semantic quality/lifecycle indicators with it.

Metrics intentionally refine the mockup labels to **Data products**, **Published**,
**Steward-created**, **Programmatically created**. Counts describe the complete
visible matching scope before pagination, independent of family grouping. Accessible
help distinguishes major-version entries from immutable patch/minor releases and
explains unknown creation evidence. Do not imply every creation-route count is
currently Published. Row badges retain the established publication labels.

Primary filters are Domain, Status, Publication method and Data quality. More
filters keeps Ownership, Product type, Certification and Classification. The
results toolbar offers server-side family grouping, numeric latest-published-major
scope, existing sorts and functional persisted column preferences. Product identity
is essential; Product type and Update frequency are optional columns. Group headers
identify stable family/environment groups, expand matching numeric majors and never
invent family-level ownership, lifecycle or quality. See the precise selection,
visibility and pagination semantics in [the catalogue API contract](../data-product-catalog-api.md).

Each product row shows its actual published version or explicitly proposed version,
readable predecessor, asset count, domain/owner, known creation provenance, lifecycle,
separate assurance badges and authoritative quality. Collapsed descriptions occupy
at most two lines, preserving the existing keyboard-accessible full-description expansion. Quality coverage says **assets assessed**; score and check coverage are
separate concepts. YAML opens the existing ODPS release viewer on demand, including
stored retired declarations. An unpublished entry has a disabled explained control;
a missing artifact on a Published entry says Unavailable. Compact authorized action
menus use the top layer to escape the table scroller and retain keyboard navigation.

Keep initial loading, stable refresh, retry, empty catalogue, no matching results,
and row-specific declaration loading/errors. Switch and column controls support
keyboard operation; disabled contracts have focusable explanations. Narrow screens
keep version/provenance information in a contained horizontal table, with wrapped
controls and a two-column summary. Preserve readable touch targets and current
navigation geometry; real descriptions and owner/domain lengths can make rows taller
than the illustrative reference.

Keep execution logs, comparisons and captures under the ignored project-root
`test-results/` directory; this guide records the lasting visual contract.

## Search and filter interaction

Use the [shared toolbar interaction](design-principles-discovery.md#shared-discovery-toolbar)
for draft selection, Apply, Clear and dismissal. Filter and sort the catalogue
through the current API before pagination; do not reinstate the earlier
loaded-only search. Lifecycle, certification and publication method remain
independent dimensions. Use the [catalogue contract](../data-product-catalog-api.md)
for facet counts, grouping, latest-major selection and URL state. Clear all
resets search/filter criteria while retaining version/grouping choices and
personal columns. Explain no matches and offer Clear filters.

## Product cards

### Card anatomy

- Product or domain icon
- Product name
- Trust or lifecycle badge
- Short value-focused description
- Domain
- Updated date or freshness indicator
- Forward action

### Visual specification

- Minimum height: `138 px`
- Padding: `18 to 20 px`
- Background: the themed surface token
- Border: the shared default border token
- Radius: `10 px`
- Product title: `16 px`, weight 600
- Description: `14 px`, line height 20 px
- Metadata: shared caption/metadata typography and secondary text roles

### Status badges

Use only badges backed by the current model and API; distinguish lifecycle, certification, access and quality. The following original examples are not a combined lifecycle enumeration:

- Certified
- In review
- Draft
- Deprecated
- Restricted
- Quality issue

Badge specification:

- Height: `24 px`
- Horizontal padding: `8 px`
- Radius: pill
- Text: `12 px`, weight 600
- Optional icon: `14 px`

### Card content principle

Describe the product in terms of business value and intended use. Avoid descriptions that merely repeat the product name or technical implementation.

## Trust model

Trust should be visible but not overwhelming. Recommended trust indicators include:

- Certification status
- Data owner
- Data-product owner
- Domain
- Last updated or validated date
- Data quality status
- Access classification
- Usage guidance
- Lineage availability

### Display hierarchy

**Card level:**

- Certification
- Domain
- Freshness

**Detail page:**

- Owner and accountability
- Quality information
- Access conditions
- Intended use
- Lineage
- Related terms and use cases

Do not compress all governance details into the landing-page card.

## Detail information hierarchy

1. Product identity and status
2. Value proposition and intended use
3. Request access call to action
4. Ownership and contacts
5. Included data assets
6. Definitions and schema context
7. Quality and freshness
8. Usage guidance and restrictions
9. Lineage
10. Related use cases and products

## Detail composition

The product header establishes identity and trust through name, certification,
health, version metadata and major-version navigation immediately below the title.
Publication badges and major-version navigation share one vertically centered row
while they fit beside the header actions, wrapping naturally when space runs out.
The complete description has its own card below About this data product, rather
than extending the hero. The overview's Data assets card shows every linked Asset,
including memberships beyond the first API page, and retains Asset detail links.
Request access follows the shared action hierarchy; favorites use a secondary
outline treatment. These actions appear only when supported and permitted.

Underline tabs organize overview, assets, business context, quality, lineage, usage, and related content where those views exist. The main column explains the product through summary, features, use cases, and datasets. Ownership, governance/classification, and related content occupy the rail. Technical detail should support understanding without dominating the overview.

## Data Product review

Keep the existing Marketplace shell and review navigation. A full-width Agent
review summary precedes the review dimensions and suggested improvements in a
roughly two-to-one desktop layout, with revision history below. Stack the cards
on narrow screens and retain the history table's contained horizontal scrolling.

Overall and dimension scores use proportional horizontal bars on a ten-point
scale, numeric values and explicit semantic labels: below 4 is **Needs
improvement**, 4 to below 7 is **Developing**, and 7 or above is **Strong**.
Missing or non-finite scores are explicitly unavailable, not zero. Clamp only
the visual bar percentage to its bounds; never alter the displayed score.
Use existing semantic theme roles, not product branding, for score states.

Show every returned dimension, including all five for a completed review.
Native keyboard-operable disclosures retain motivation, criterion findings,
confidence, provisional status and evidence gaps. Number and separate the real
suggestions in their existing order without inventing titles, priorities or
supporting-evidence destinations. The guidance callout explains that reviews
are advisory and publication requirements still apply.

Preserve loading, empty, failure, permission, retry and revision-history
behavior. Progress bars have accessible names and values; textual states make
color non-essential. Validate bar and badge contrast in both themes, visible
keyboard focus, responsive wrapping and absence of page-level overflow.

## Versioned Data Product detail and declaration viewer

The supplied [Product detail](product-detail-reference.png)
and [YAML viewer](yaml-viewer-odps-reference.png) guide the
implemented publication surfaces. Preserve the compact tinted hero, navy
hierarchy, restrained orange actions, bordered cards, broad main column and
narrow supporting rail. Existing comments, quality, ownership, business terms
and Data use contracts remain part of the same Product page.

Creation badges describe the trusted creation route, not the owner's job:
Steward-published means Marketplace UI; Engineering-published means API or MCP.
An unknown legacy method remains unavailable. The latest release channel and
authenticated publisher are separate, and never inferred from ownership.
The Releases tab and explicit predecessor links use authorized server projections.
There is no duplicate horizontal release strip; publication information remains
in the hero, Publication card and Releases tab. Viewing and Latest major are separate labels;
an unpublished major proposal is not a published or maintained version.

The Publication card follows Ownership. Real provenance is optional; do not
invent pipeline names or hide steward enrichment. Shared Asset badges link only
authorized same-family majors. Selecting a table never selects its columns.
Managed interface edits go through publication validation; preparing a new major
creates an unpublished proposal with fresh ownership acknowledgement and no
copied certification or consumer contracts.

The read-only native modal uses a selected release toolbar, recorded actor/channel,
actual declaration sections, publication-time checks and a line-numbered code
pane with local scrolling. Copy and download preserve original submitted YAML
bytes; generated declarations are explicitly labeled. Initial and New major
checks are informative, not green compatibility claims. Contents and checks
collapse on narrow screens; Escape, focus trapping and focus return use the shared
dialog shell.

Intentional differences from the images: the pinned standard is ODPS 1.1.0, not
the illustrative YAML structure; only existing sections and recorded evidence
appear. Fixtures show honest unassessed quality and actual publication channels,
not invented Databricks runtime status. The designer comparison strip and
illustrative disclaimer are not application UI. The normal application shell,
accessible text sizes and adaptive dark palette are retained.

See [user/API behavior and reproducible validation](../data-product-publication-ui.md)
and the [original reference index](design.md#reference-pages). Snapshots and
same-family sharing do not establish physical runtime compatibility; the viewer
does not run a live catalog drift check.

### Published Data Product membership controls

Keep the Find and link data assets manager available after publication. Linked rows
retain visible disabled Remove/Exclude controls, using existing muted text and subtle
surface tokens. Display the backend's removal reason persistently and associate it
with each disabled control through `aria-describedby`; a hover title supplements
rather than replaces keyboard/touch access. Existing linked memberships remain
protected after Contained/Retired, regardless of consumer-contract references.

Authorized Link actions stage an addition in the existing release dialog and require
a compatible minor release. The proposed selection cannot exclude protected current
memberships. New major proposals can select a different subset without removing
predecessor memberships. Keep working-state removal and its existing confirmation.
Refresh linked rows after server-confirmed publication. Use the existing responsive
manager layout and dialog shell; no new approval step or page-wide disabled state.

### Standard Data Product creation modes

Place a semantic radio group near the start of the existing create form:
“New independent data product” (default) and “New major version of an existing
data product”. The second mode reveals the shared searchable AppSelect for an
eligible predecessor and a read-only proposed semantic version. Results show name,
current release, domain, environment and ID, using a bounded server-side search
page with Previous/Next controls inside the picker. Paging preserves the query.
Keep keyboard search/selection, focus treatment and loading/error/retry
patterns consistent with the existing form.

Show “Based on [product] · v[current release]” with a predecessor link. Explain:
“Creates a separate data product in the same family. The existing version and its
data use contracts remain unchanged.” Display inherited domain, owner, type and
frequency read-only under the existing successor policy, and explain that ownership
must be acknowledged again. Name and purpose stay user-authored. Show the existing
asset-selection manager with editable prefilled explicit outputs. Switching back
clears family/version/output context and preserves independent form input. Ignore
responses superseded by mode/predecessor changes.

Use the current responsive editor, shared spacing/surface tokens and disabled field
styles in light and dark themes. Keep proposal state explicit: Build and Proposed
v2.0.0, with View contract disabled until publication succeeds. Success navigates to
the new product detail and its predecessor/family links. Recoverable conflicts keep
input and display the authorized existing-successor link in the existing inline
error area. Submission uses the existing pending state without another approval
dialog. The dedicated detail-page new-major workflow remains available.

## Related documentation

See [Data Products](../data-products.md) and the [publication UI contract](../data-product-publication-ui.md) for current behavior.
