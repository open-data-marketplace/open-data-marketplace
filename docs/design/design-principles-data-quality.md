# Design principles: Data Quality

Asset and check inventories, measurements, trends and honest assessment states.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Asset and check overviews

The `#data-quality` overview follows the established branded collection composition: shared hero and breadcrumbs, compact summary cards, a left filter rail, and a paginated Asset inventory. Quality browsing is public in public access mode; private deployments retain sign-in. Its hero illustration is `client/src/assets/hero-data-quality.svg`. The capability uses the centralized `badge-check` identity with the existing Data Asset blue token; this identifies the capability only and never replaces semantic green, amber, red, or neutral quality outcomes. Scores, RAG states, check counts, and daily trend values come from the Data Quality API. Assets without assessments remain in the inventory as unassessed.

`#data-quality/checks` reuses this hero, dimensions, typography, artwork and
slogan. Compact **Assets overview / Quality checks** navigation sits immediately
below the hero, without increasing its height. The checks view follows the
[checks reference](data-quality-checks-reference.png): four check-centric cards,
shared filter rail, and a horizontally contained evidence table. Check and Asset
links, measurements, actual thresholds, 30-day trends and history actions remain
usable at narrow widths and in both themes. The existing check-history dialog
adds measurement periods and full paginated persisted results.

The shared page container owns the checks inventory gutters.
Both inventory headers use the same shared inset and heading margins, so switching
views does not shift their title spacing.
Evidence columns use consistent widths and wrap long names; narrower screens scroll within the
keyboard-focusable table region rather than widening or clipping the page.
The standalone Checks table shares the Assets overview and Datasets tables' cell
typography, spacing, and minimum row height. Check icons align with the Check name
header at the same leading inset as the Datasets table.
Search focus surrounds the complete rounded control, including its icon, rather
than drawing a second rectangular outline around the inner input.

Reference differences are deliberate: counts, names, Domain assignments and
measurements use actual records rather than mock values; public readers do not
see connector paths; sparklines are neutral unless measurement semantics justify
a quality direction. Incompatible numeric units and structured history never
share a fabricated numeric scale. Empty histories, loading and failures have
explicit states. Historical threshold lines appear only when actual thresholds
are unchanged, numeric and unit-compatible.

## Datasets inventory

`#data-quality/datasets` adds the third route-backed tab under the existing Data
Quality hero. It reuses the overview's KPI card styling, filter rail, inventory
header and pagination rhythm, plus shared searchable selects, status badges,
person initials and compact action menus. The filter rail uses the same
narrow-screen disclosure; the table scrolls inside its own focusable region.
The Rows per page picker uses the same compact select as other Marketplace inventories.
Dataset row actions use the shared menu's full-width items for both detail links.
The Assets overview and Datasets tables share cell typography, padding, alignment,
and minimum row height. Rows can still grow to fit longer content or status badges.

Each row is a canonical physical Table with active Checks, including Checks on
contained Columns. Aggregation, current-result selection, status, filtering,
sorting, pagination and full-scope summary counts are server responsibilities.
Dataset status describes the worst current outcome, not a second calculation
of the existing weighted Asset score. Missing, stale or failed evidence never
proves health.

The reference's Version, verification and Anomalies columns are omitted: the
current Soda import does not retain verified values for them. Export and bulk
selection are also omitted because this inventory has no supported bulk/export
operation. Ownership is the Table's canonical data owner, not a Soda or Domain
owner. Only real Table details and quality-details actions are offered. Public
readers retain source names but do not receive private connector paths.

Five KPI cards include a neutral Not assessed category. Nonzero outcome counts
are semantic buttons, not tooltips: their teleported, non-modal Check preview
reuses the shared anchored-panel placement helper and the existing Check dialog.
Hover intent is 180 ms with a 200 ms pointer-gap grace period; focus opens
immediately, click/tap pins, and Escape restores the trigger without reopening.
Tab/Shift+Tab preserve logical row navigation despite Teleport. Panels flip and
shift within the viewport, scroll internally and retain light/dark semantic
colors. Canonical Dataset links open their Data Quality detail; dates use UTC.

Existing scoped Check reads supply at most ten current Check definitions per
status, including contained Columns. Not assessed combines two bounded error
and not-evaluated reads, deduplicates IDs and still renders at most ten rows.
A per-row/status 30-second cache is invalidated by inventory refresh/unmount.
No scan, full-history request, new endpoint or metadata creation is needed for
previewing; detailed history loads only when the existing Check dialog opens.

## Physical Asset quality detail

`#assets/{id}?tab=data-quality` retains the canonical Asset hero and native tabs.
The current score and check counts share a compact summary. A disclosure holds
Dataset details and scope. Check search stays visible above the full-width
evidence table, with a separate filter disclosure. A shared tab panel groups
Quality history, Recent executions, Assessment history and Soda contracts and
scans. The earlier reference shows these sections stacked with a sidebar.
Current effective and direct scores remain distinct, including equal-score cases.
Scoring and contributor details use collapsed keyboard-accessible disclosures.

Table Checks and contained Column Checks share one evidence table pattern;
Column pages omit Table-only filters and nested Column groups. All desktop
evidence columns fit their card; narrow screens use a contained, focusable scroll
region. Search, theme roles, status badges, dialogs and pagination reuse existing
components. Actual bounded recent Results use distinct quality/technical-error
tiles with keyboard-readable execution and measurement details.

The score chart remains persisted direct assessment history. The adjacent
outcome chart uses actual observations without carry-forward or fabricated scan
success. Observation executions are labelled honestly; raw execution status
does not replace Check outcome. Providers shown are page-scoped, and canonical
ownership/Source/Domain metadata is not inferred from Soda. Missing versions,
anomalies, measurements or units are not invented to match the reference.

## Related documentation

Within a Data Domain, the Assets/Checks switch, search, dropdowns and Clear all form a compact toolbar above the inventory. Both inventories reuse the shared filter panel: search stays first at the same width, followed by the view switch and view-specific filters. The embedded inventory shares the full width and horizontal edges of the Domain quality metrics above, without additional page gutters. Controls align and wrap within the available card width; both inventories use the same narrow-screen filter disclosure with search always visible. Standalone quality inventories retain their left filter rail.

See [Data Assets](../data-assets.md) and [quality consistency and versioning](../data-quality-consistency-versioning.md) for the underlying evidence and display contracts.
