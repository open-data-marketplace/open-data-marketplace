# Marketplace visual design system

Open Data Marketplace is a metadata discovery and governance application built with
Vue/TypeScript, FastAPI and PostgreSQL. The current
[shared principles](../../../docs/design/design-principles.md) and
[design philosophy and references](../../../docs/design/design.md) define the
visual contract. Topic guides under `docs/design/` describe implemented patterns;
older mockups convey intent, not additional features or fixed coordinates.

## Token ownership and color roles

- `tokens.css`: shared primitives for color, typography, spacing, borders, radii,
  shadows and motion.
- `themes.css`: semantic light/dark roles.
- `branding-presets.css`: coordinated branding overrides, including Settings previews.
- `WelcomePage.vue`: the existing calm workspace palette scoped to the application.

Use resolved roles such as `--fg-heading`, `--fg-secondary`, `--link-color`,
`--link-hover`, `--standard-action-text`, `--bg-surface`, `--border-default` and
`--focus-ring`. The workspace resolves links/navigation to navy/slate in light
mode and readable light colors in dark mode. The selected brand accent is reserved for identity
and deliberate brand actions. Do not overwrite these roles with brand primitives
inside a routine component. The global navbar is a deliberate brand surface: its
selected underline uses `--navigation-active-indicator` and its hover uses
`--navigation-hover-text` / `--navigation-hover-background` consistently on Discover
and catalogue pages. Page tabs retain `--link-color`. Brand variants remain coordinated through the existing
preset system. Semantic green, amber and red communicate outcomes; entity accents
identify catalogue kinds. Neither meaning replaces the workspace action palette.

## Shared composition

Use `MarketplacePage` for the page frame, integrated breadcrumb and shared hero.
Simple catalogue identities use its default title/description/brand/actions slots;
rich entity identities retain a custom header. Put additional hero controls in
`hero-after`. `MarketplacePageContainer` owns the shared content cap/gutters.
Use `MarketplaceDetailLayout` for content/sidebar tracks and existing shared
controls for buttons, badges, search, selection, tables and pagination.

Use consistent section and metadata typography from the shared scale. Keep
metadata subordinate to entity titles. Prefer thin borders and spacing over
shadows. Preserve the semantic entity icons and circular person avatars. Decorative
artwork stays decorative; titles and descriptions are real HTML.

Source System section navigation is the sole compact-spacing exception: its local
styles use `--space-2` between tabs. Other pages retain the shared `--space-5` gap;
tab padding, typography and interaction states remain unchanged.

Developer Portal overview cards, quickstart and API reference panels use the same
compact hierarchy: 19px semibold panel headings, 16px semibold subsection headings
and 14px regular supporting text, resolved through the shared typography tokens.
Code examples retain their separate monospace presentation.

Use narrow-screen filter disclosure instead of stacking long expanded rails above
results. Preserve applied selections and reset behavior. Let content wrap naturally
and tables scroll within their container. Keep one set of controls and IDs across
responsive modes. Inputs, action menus, comboboxes and tabs retain their distinct
keyboard contracts, accessible names and visible focus. Use explicit labels for
status and never rely on color alone.

## Shared dialogs and pagination

Import [MarketplaceDialog](../components/shared/MarketplaceDialog.vue) and
[MarketplacePagination](../components/shared/MarketplacePagination.vue) from
`src/components/shared/`. The Data Use Contract overview demonstrates both.

- Mount a dialog with `v-if` and remove it on `close`. Give it a title. The default
  heading connects the title and optional description to the native dialog.
  If replacing the heading, bind the heading slot's `titleId` to the visible title.
  Use the default slot for the scrolling body and `footer` for actions.
  Use `wide` or `widescreen` only when the content needs it.
- Pass `busy` during writes and guard the form's own submit and cancel controls.
  The shell guards Escape, backdrop and its close button, consults registered
  unsaved changes and restores focus and scrolling on unmount. Close nested
  dialogs from the inside out. Existing `tag-dialog` and `tag-button` hooks are
  retained for compatibility. The shell loads shared controls independently of
  Tag management. Standalone cards using those controls import
  [dialog-controls.css](../components/shared/dialog-controls.css) directly.
- For offset paging, pass the current page's row count, the filtered server
  total and a positive page size. Handle the one-based `page` event in the
  page owner. With `hide-single-page`, zero results announce “Showing 0–0 of 0
  products” and one announces “Showing 1–1 of 1 product” without navigation.
  With 21 results at 20 per page, page two requests offset 20 and shows the
  last row. Keep cursor-based workflows separate.

```vue
<MarketplacePagination
  :offset="offset"
  :count="rows.length"
  :total="total"
  :page-size="pageSize"
  singular="product"
  plural="products"
  :loading="loading"
  hide-single-page
  @page="loadOffset(($event - 1) * pageSize)"
/>
```

## Control styling contracts

[MarketplaceFilterPanel](../components/shared/MarketplaceFilterPanel.vue)
sizes native selects and triggers that opt into `marketplace-filter-control`.
Use the panel's inherited `--filter-control-height` and `--filter-label-color`.
AppSelect, FilterDropdown and MarketplaceDateField own their text, icons and
truncation. Keep wrapper and child ordering private. The panel owns disclosure,
spacing and Escape after a nested picker has handled its own dismissal.

Import [catalog-actions.css](../components/shared/catalog-actions.css) for
the following existing variants. Use native buttons with an explicit type and
`disabled` during pending operations.

- `secondary-button catalog-secondary` provides the compact 42px minimum
  for Retry and Clear filters on Users and Data Domains.
- `button button-danger button-danger-filled` confirms Data Domain deletion,
  steward removal and agent conversation deletion. Keep each workflow's
  confirmation and authorization checks. Reversible unlink, rejection with a
  reason, outlined user deletion and Settings credential actions retain their
  existing treatments. The danger marker alone does not select a filled style.

Use `--font-weight-semibold` for semibold controls, `--border-width` for
standard outlines and `--line-height-body` for body copy and longer form text.
Decorative lines and compact typography can have distinct measurements.

## Validation and evidence

Inspect retained references before changes, then compare the running page at wide,
intermediate and narrow viewports in both themes. Include long text, keyboard
focus, loading, empty and recoverable error states as applicable. Run checks from
root/client AGENTS.md. Missing assets or browser access are blockers to report,
not grounds to claim a visual match. Store all generated evidence under ignored
project-root `test-results/`; this directory and `docs/` are not evidence archives.
