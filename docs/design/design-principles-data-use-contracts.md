# Design principles: Data Use Contracts

Review overview, ODCS workspace, approval context and immutable declaration viewers.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Review overview

The supplied Data Use Contracts mockup defines the compact review workspace:
existing shell, shared illustrated catalogue hero with an integrated breadcrumb,
and a white Request data access action,
five lifecycle cards, personal attention banner, four task tabs with the shared
page navigation's theme-aware selected underline, a shared-surface
filter toolbar, seven-column table, pagination and compact guidance. Preserve the
homepage. Reuse shared components and the runtime theme tokens rather than copying
the mockup's illustrative CSS values. Orange attention accents use the existing
`--data-product-publication-accent` (`#EA650D`); filled actions retain the accessible
darker brand action token.

Keep effective approved scope visible alongside a newer proposal. Missing historical
ODCS and unknown validation are explicit states. Show product-specific assignments
in expandable approval details, and highlight only backend-authorized personal
reviews. Owner progress deduplicates people without hiding independent product
decisions. At narrower widths the KPI grid wraps (two columns on mobile), controls
stack, tabs scroll and only the table scrolls horizontally. Light and dark themes
retain semantic status colors and visible focus. Browser evidence and comparison
notes live in `test-results/duc-overview/`; original design references are never replaced.
See [the UI contract](../data-use-contract-ui.md#odcs-review-overview) for precise
KPI, scope, validation, approval and activity semantics.

## Data Use Contract ODCS workspace

The supplied [Data Contract workspace](data-contract-reference.jpg) and
[YAML viewer](yaml-viewer-odcs-reference.jpg) govern the Contract detail's new
Data contract and Revisions sections. Preserve the Marketplace shell, breadcrumbs,
overview, product approval evidence and explicit administrator override. Use a
shared compact entity hero with its integrated breadcrumb and title alignment,
existing underline navigation, horizontal compact metrics and
a roughly 70/30 schema/review grid. Below 1080px the review rail stacks beneath the
schema. Product cards show copied owners, domain and backend-provided editable or
locked scope badges. Stable-bound tables retain physical names and source-qualified
locations; dense column rows expose Include, Exclude and supported Mask policies.
Row filters remain table-level structured predicates, with read-only backend previews.

The review rail carries the assigned owner, reason, resulting projection summary,
validated save/approval confirmations, approval progress and immutable timeline.
Optional usage restrictions and fingerprints use disclosures to retain the primary
review hierarchy. Historical snapshots are read-only. Full-width semantic comparison
uses explicit Before/After labels, red/green differences and amber masking changes.
Approval events may show no content difference. Current, effective approved and
implemented pointers stay distinct; approved never implies provisioned.

Owner and administrator usage-review dialogs share the 70rem
`--usage-review-dialog-width`, constrained to the viewport with internal scrolling.
Override the generic small-dialog maximum so the schema and policy dropdowns remain
readable. Wider owner dialogs arrange request context in two columns; mobile keeps
a single column. Initial focus stays on the review heading while scope loads.
Administrators use the same server-authorized Include/Exclude/Mask, approved masking
picker and table filter editor, while approval remains an explicit reasoned override.
Copied owners remain unchanged. Unsaved addendums disable approval and require a
discard decision on close. Historical contracts without ODCS snapshots explain
why these policy controls are unavailable instead of inventing a requested schema.

The native YAML modal uses a large centered surface, dimmed backdrop, revision and
validation toolbar, line-numbered syntax-colored read-only content, search, copy and
download footer. Copy/download return the selected immutable stored YAML artifact, preserving
valid standard fields and its original stored formatting rather than adopting illustrative nonstandard mockup fields.
Focus cycles inside the modal, including loading/error states, and Escape restores
the initiating control. Theme roles and shared controls retain contrast in light and
dark modes; mobile controls retain touch targets and local code scrolling.

See [component/API behavior](../data-use-contract-ui.md) and the
[original reference index](design.md#reference-pages). The implementation uses
readable existing font sizes and explicit physical/classification evidence, making
long contracts taller than the illustrative reference. The two supplied images are
preserved unchanged; the existing repository Contract detail images provide the
overview reference.
In the Overview summary, the requester name matches the date values in size and
weight while retaining the identity badge and, for people, the profile link.

## Personal request summaries

- Request status
- Product
- Requester
- Approver or current owner
- Submitted date
- Last update
- Next action

## Related documentation

See [Data Use Contracts](../data-use-contracts.md) and the [UI contract](../data-use-contract-ui.md) for current review and approval behavior.
