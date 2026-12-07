# Design principles: Discovery and search

Discover hero, search scopes, discovery toolbars, landing hierarchy and supporting panels.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Discover and search

Discover uses the wide Home artwork with a proportional cover crop, matching
the [Welcome reference](welcome.png): arch on the right, pale text area on the
left. Preserve the existing content-driven hero height when replacing artwork.

Discover introduces trusted data with a landscape hero and a pale overlay behind text. The search field is the dominant control, with an optional scope selector and quick category chips. Below it, domain cards precede popular products, supported by a right rail for guidance and recent activity.

Cards communicate identity, description, count or metadata, and a clear route onward. Product certification stays secondary to the product name. Search controls use accessible labels; placeholders do not replace them. Search scope and result behavior come from implemented product requirements.

## Discover hero and global search

### Hero content

Recommended structure:

1. Shared integrated Home breadcrumb, aligned with catalogue-page breadcrumbs
2. Clear H1 focused on user value
3. One-sentence supporting message
4. Main search field
5. Search-scope chips

Example:

> **Discover trusted data across NN**
>
> Find and reuse governed data products to create value for customers, colleagues and society.

### Search field

- Height: `56 px`
- Background: the existing landing search surface
- Border: the existing landing search border
- Radius: `10 px`
- Search icon: `20 px`
- Input text: `16 px`, regular
- Placeholder: the existing readable placeholder role
- Left padding: `20 px`
- Integrated scope selector may appear on the right.
- Keep its corners rounded like the adjacent Search action, including hover, focus and open states.
- The scope dropdown fits full category labels within the viewport without resizing its search-bar trigger.

### Focus state

- Workspace search and controls use the existing `--focus-ring` and `--focus-ring-soft` aliases for visible keyboard focus.
- Discover retains its existing branded search focus treatment. Do not apply a global green or navy override to the landing search.

### Search-scope chips

- Height: `32 px`
- Horizontal padding: `12 px`
- Gap: `8 px`
- Radius: pill
- Use existing Discover chip surface, hover, selection and text tokens in both themes.

## Landing page hierarchy

Discover retains its composition within the shared `--layout-container-wide`
(1680px) cap and `--app-page-padding` gutters, aligning hero and body content
with other pages. Its search
uses `--landing-search-max-width` (`clamp(55rem, calc(50vw + 10rem), 64rem)`),
constrained by available width on smaller screens. The desktop content occupies
roughly eight or nine grid columns, with three or four for supporting content;
Domain and Product card grids can show three cards per row where space permits.
Hero height follows content rather than a fixed mockup measurement.

On desktop, compact Start exploring cards and a populated Recent activity panel
share a bottom edge. Empty activity panels and stacked tablet and mobile layouts
retain their natural content height.

1. Global navigation
2. Hero and search
3. Search-scope filters
4. Explore by domain
5. Popular or recommended data products
6. Support or guidance panel
7. Recent activity

## Discovery supporting panels

### Purpose panel

Use a soft green feature panel to explain the purpose or benefit of the marketplace.

- Background and optional border: existing theme-aware guidance-panel roles
- Radius: `12 px`
- Padding: `24 px`
- Heading and body: shared typography roles for the panel's purpose and density

### Recent activity

- Themed surface with subtle border
- List items separated by spacing or light dividers
- Activity icon: `36 to 40 px` circular background
- Item title: `14 px`, weight 600
- Supporting text: `12 to 14 px`, muted
- Provide View all only when a complete activity page exists

### Rules

- The right rail should support, not compete with, discovery.
- The purpose dialog's Browse domains action opens Data domains (`#domains`).
  Former `#catalogue-domains` bookmarks open that same live catalogue; the separate
  sample-based Explore by domain page is removed.
- Recent activity shows up to six of the signed-in user's newest accessible activities.
- Avoid more than two stacked panels on the landing page.
- On smaller screens, move the rail below the main content.

## Search-scope availability

- Discover category shortcuts stay on one non-scrolling row. Hide whole chips that do not fit, restore them when space becomes available, and keep every category available in the Search scope dropdown.

## Shared discovery toolbar

- Data Products and Use Cases share `MarketplaceFilterBar`, compact search and `FilterDropdown` controls. Page-level configuration supplies the filter labels, icons, options and selected values.
- Dropdown selections are drafts until Apply; Clear clears the draft. Escape or clicking outside cancels uncommitted changes. One dropdown opens at a time.
- Clear all resets search and every filter, but retains sorting. It is disabled when no search or filters are selected.
- On small screens search takes a full row and filter controls wrap below it. Shared styles use existing theme tokens in light and dark modes.

Search results reuse the compact Domain tree inline in the existing filter rail.
Parent and subdomain counts come directly from the current search response, not
catalogue totals or summed descendants. Ancestors missing from the bounded facets
are disabled structural paths without invented counts. Search retains independent
multi-selection of exact Domain IDs and immediate filtering; disclosure and local
Domain-name search never submit a new catalogue query.

## Related documentation

See [search and discovery](../search-and-discovery.md) for current search behavior and supported capabilities.
