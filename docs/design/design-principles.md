# Marketplace design principles

This guide defines shared UI rules for the Vue application. Read the
[design philosophy and original references](design.md) for intent, then use the
relevant topic guide below. Shared rules apply to every topic: a feature does not
get a separate type scale, palette, focus treatment or responsive standard.

The implemented calm workspace, branded Discover composition and approved
Product typography are the baseline. Older mockup dimensions describe visual
intent rather than fixed coordinates or additional product capabilities.

## Topic-specific design principles

| Guide                                                                    | Scope                                                                                                |
| ------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------- |
| [Data Products](design-principles-data-products.md)                      | Catalogue, product cards, trust, publication, release viewers and membership controls.               |
| [Domains](design-principles-domains.md)                                  | Data Domain discovery and stewardship; Application Domain navigation and technical responsibilities. |
| [Use Cases](design-principles-use-cases.md)                              | Portfolio cards and lists, strategic assessment, filters and governed detail sections.               |
| [Data Use Contracts](design-principles-data-use-contracts.md)            | Review overview, ODCS workspace, approval context and immutable declaration viewers.                 |
| [Data Quality](design-principles-data-quality.md)                        | Asset and check inventories, measurements, trends and honest assessment states.                      |
| [Data Issues](design-principles-data-issues.md)                          | Issue navigation, reporting receipts, triage and remediation-planning presentation.                  |
| [Glossaries, Business Terms and taxonomy](design-principles-taxonomy.md) | Glossary browsing, Business Term pagination and reviewed taxonomy imports.                           |
| [Users and tasks](design-principles-users-and-tasks.md)                  | Profile sections, scoped issue collections and assigned approval decisions.                          |
| [Administration](design-principles-administration.md)                    | External Agent permission selection and External Application credential management.                  |
| [Discovery and search](design-principles-discovery.md)                   | Discover hero, search scopes, discovery toolbars, landing hierarchy and supporting panels.           |
| [Authentication](design-principles-authentication.md)                    | Dedicated sign-in composition and supported authentication controls.                                 |

The [shared layout principles](#5-spacing-and-layout) defines component composition and
container ownership. [Data Product publication contract](../../server/app/data_products/README.md#5-apply-one-publication-policy-across-all-channels)
defines publication architecture and domain rules; the topic guides describe
their UI presentation. Use the [client styling guide](../../client/src/styles/README.md)
for CSS ownership and the [documentation rules](../AGENTS.md) for maintenance.

## Missing destinations

Unknown Marketplace routes and genuine primary entity-read `404` responses show
the shared `MarketplaceNotFound` card inside the unchanged shell. Keep the
requested URL visible, use the standard breadcrumb without identifiers, and
offer Back to catalogue (`#products`). Only entity failures offer Try again;
retry remounts the current reader and preserves its ordinary loading state.
Contact support opens the existing Marketplace support dialog.

Only the current route's primary reads can replace its content. Missing related
records, mutations, stale responses after navigation, network failures and server
errors do not mean the page is missing. `401` retains session recovery and `403`
retains access-denied handling. Use theme-aware surfaces, a restrained orange
search illustration and the existing button styles; do not add misleading
permissions or change-confirmation copy to a failed read.

## 1. Design vision

Open Data Marketplace should feel like an enterprise product for discovery and governed use. The experience should be simple, confident, trustworthy and business-friendly.

The design is built around five ideas:

1. **Discovery first**: search is the primary interaction.
2. **Business language first**: expose domains, products, owners, quality and usage, not underlying platform complexity.
3. **Trust made visible**: clearly display certification, status, ownership and freshness.
4. **Flat and restrained**: use borders, spacing and typography instead of decorative shadows.
5. **Restrained branding**: use a calm navy/slate workspace hierarchy. Apply the selected brand accent to identity and deliberate primary actions, and preserve entity and semantic colors.

## 2. Core design principles

### 2.1 Search is the front door

- Place the global search field prominently in the hero area.
- Search across data products, domains, business terms, use cases and owners.
- Use short filters or search scopes directly below the main search box.
- Keep search available from every primary page.

### 2.2 Prioritize discovery over administration

- Normal users should primarily see Discover, Domains, Data products and Use cases.
- Place administrative functionality behind a dedicated Admin area.
- Avoid a large permanent sidebar when only a few navigation items are required.

### 2.3 Business concepts over technology concepts

- Use terms such as data product, business definition, owner, quality and access.
- Follow industry best practices for data management and keep the default consumer journey focused on business concepts.
- Reveal technical metadata progressively on detailed pages when relevant.

### 2.4 Progressive disclosure

- Cards should show only the information needed to evaluate an item quickly.
- Detailed metadata should appear on the product detail page.
- Do not overwhelm the landing page with governance properties.

### 2.5 Flat, precise and purposeful

- Prefer 1 px borders, clear spacing and gentle surface changes.
- Avoid large shadows, glass effects and decorative gradients. Preserve the subtle subject-colored detail-header treatment defined under Imagery.
- Use animation only to clarify interaction.

### 2.6 Consistent and scalable

- Use reusable components, tokens and an 8 px spacing system.
- Use the same status patterns across domain, product and request pages.
- Design components to support long names, different languages and variable metadata.

Navigation links in the shared page-header action group retain the standard
button surface: white in light mode and the themed surface in dark mode, with
matching hover and focus states. Ordinary content links remain text links.

### 2.7 Accessible by default

- Target WCAG 2.2 AA.
- Maintain a minimum contrast ratio of 4.5:1 for normal text and 3:1 for large text and essential UI elements.
- Do not communicate status through color alone.
- Ensure all actions are keyboard accessible and have visible focus states.
- Use a minimum interactive target of 44 × 44 px where practical.

### Workspace and entity identity

- Apply the calm interaction palette to routes other than Discover, including catalogue overviews, detail pages, search results and administration. The `marketplace-app--workspace` class scopes these overrides; it is not applied on `#discover`.
- Preserve Discover's approved photographic hero, orange search actions, navigation accents and branded content. Workspace styling must not leak into that route.
- Detail headers use a compact subject-colored surface instead of photographic or graphical heroes. Preserve breadcrumbs, identity, metadata, tabs, content, permissions and business actions; omit decorative slogans, artwork, photo overlays and fixed hero height.
- Reuse the current page composition and header components; do not introduce a parallel detail shell.
- Keep entity visual identity, semantic status, primary-action branding and workspace interaction colors independent. A neutral workspace must not turn every entity icon navy or every status gray.

## 3. Color system

Use semantic theme roles rather than copying colors from mockups. Shared
primitives live in [tokens.css](../../client/src/styles/tokens.css), theme roles
in [themes.css](../../client/src/styles/themes.css), and the workspace scope in
[WelcomePage.vue](../../client/src/components/application/WelcomePage.vue).
There is no `theme.css` in this checkout. Entity gradients load through the
existing visual registry; preserve that loading boundary.

- Use `--bg-canvas` for the overall page and `--bg-surface` for cards and navigation so both themes remain supported.
- In light-theme workspace pages, use navy for headings, ordinary links, active navigation, selected tabs and focus indicators; use the corresponding dark-theme aliases described below.
- Keep light-theme standard actions white with navy text and a slate outline, with themed equivalents in dark mode. Routine Create, Add, Manage and Assign actions stay neutral; reserve a filled brand action for a final Create, Save or Confirm.
- Apply workspace colors outside Discover. Let the landing page resolve its hero, search, navigation and branded content through the selected theme.
- Retain subject-specific icon colors and semantic status colors; neither should be replaced by the workspace interaction palette.
- Use the configured brand accent sparingly in workspace pages.
- Do not set large content areas in saturated orange or green.
- Do not use semantic colors decoratively.
- Pair every status color with text and, where useful, an icon.

The client applies the workspace hierarchy through `marketplace-app--workspace` and existing theme tokens. Standard entity actions use the shared `marketplace-action-button` style; landing-page actions keep their existing brand treatment.

### Workspace palette and both themes

| Runtime token            | Light-theme value | Purpose                                                               |
| ------------------------ | ----------------- | --------------------------------------------------------------------- |
| `--workspace-navy`       | `#10264A`         | Headings, primary text, ordinary links, selected navigation and focus |
| `--workspace-navy-hover` | `#0D1E39`         | Link hover                                                            |
| `--workspace-slate`      | `#5B6B82`         | Supporting text and standard-action outlines                          |
| `--workspace-surface`    | `#F5F7FA`         | Page canvas and subtle control surfaces                               |
| `--workspace-border`     | `#E2E8F0`         | Default borders and dividers                                          |
| `--workspace-hover`      | `#EDF1F7`         | Hover surfaces                                                        |

- In dark mode, retain the existing dark neutral canvas and surfaces. Use `--workspace-dark-link` (`#B7C8E8`) for ordinary links, active navigation and focus, and `--workspace-dark-link-hover` (`#D8E2F2`) for link hover.
- Dark standard actions use the surface background, light neutral text and `--workspace-dark-slate` (`#8291A7`) outlines. Hover surfaces use `--workspace-dark-hover` (`#293342`); do not reuse white light-theme control backgrounds.
- Components consume semantic aliases such as `--fg-heading`, `--fg-secondary`, `--link-color`, `--focus-ring`, `--border-default` and `--standard-action-*`, rather than hard-coding the palette.
- Search-result headings, View all links and their hover/focus states follow these aliases in both themes.

## 4. Typography

### Reference and font family

Use the approved running `#products` and `#products/22` pages as the typography
reference, reviewed on 15 November 2026. The role scale and token mapping below define the shared contract. This contract supersedes the earlier conceptual
40/28/22/18px workspace heading ladder and proposed alternative font stacks.

Use `--font-family`: `'Segoe UI', Arial, Helvetica, sans-serif`. Preserve the
existing platform fallbacks. Monospace is reserved for technical identifiers,
queries and code. Discover and authentication retain their display compositions.

### Type scale

| Role                            | Baseline size                        | Weight                         | Leading | Existing token / usage                                                                 |
| ------------------------------- | ------------------------------------ | ------------------------------ | ------- | -------------------------------------------------------------------------------------- |
| Page/entity title               | 32px desktop; 24px at narrow widths  | 700                            | 1.2     | `--font-size-page-title`; shared hero switches to `--font-size-section-title` at 720px |
| Large section/group heading     | 24px                                 | 700                            | 1.35    | `--font-size-section-title`; use for a group of panels, not each panel                 |
| Detail panel heading            | 19px                                 | 600                            | 1.35    | `--font-size-card-title` with `--font-weight-semibold`                                 |
| Hero description / reading text | 16px                                 | 400                            | 1.5     | `--font-size-body`                                                                     |
| Controls and field labels       | 14px compact; 15px standard controls | 400 values; 600 actions/labels | 1.5     | `--font-size-small`, `--font-size-control`                                             |
| Detail navigation               | 14px                                 | 500 inactive; 600 selected     | 1.5     | Existing shared page navigation                                                        |
| Dense table content / captions  | 13px                                 | 400 content; 600 identity      | 1.5     | `--font-size-caption`                                                                  |
| Dense table headers             | 12px                                 | 600                            | 1.5     | `--font-size-badge`; Product table reference                                           |
| Supporting metadata             | 13–14px                              | 400–500                        | 1.5     | `--font-size-caption`, `--font-size-metadata`                                          |
| Status/version badges           | 12px                                 | 600                            | 1.5     | `--font-size-badge`                                                                    |

Use the role, rather than the HTML heading number, to choose visual size. Semantic headings still follow document hierarchy. Dense previews may use 16px titles without establishing a smaller detail-panel default.

Shared Comments, Tags and Classification headings retain their existing
19px/700 utility-panel distinction. Equivalent entity-information panels use
19px/600. Global element defaults live in
[typography.css](../../client/src/styles/typography.css); reuse the existing
primitives, scoped aliases and shared components rather than per-page scales.

### Font weights

Use 400 for reading text, 500 for quiet emphasis/inactive navigation, 600 for
controls and entity-panel headings, and 700 for page/group headings and existing
utility-panel headings. The implemented shared emphasis token is
`--font-weight-semibold` (600). `--font-weight-card-title` aliases
`--font-weight-semibold` so equivalent cards
retain the same emphasis.
The historical `--font-regular`, `--font-medium`, `--font-semibold` and
`--font-bold` names are not runtime tokens. Do not copy them into components.
Avoid weights below 400 and bold paragraphs.

### Text colors

Consume semantic aliases: `--hero-heading` for the shared hero title,
`--fg-heading` and `--fg-primary` for workspace hierarchy, `--fg-secondary` for
supporting content, and `--link-color` / `--link-hover` for links. Light hero
headings are `#101820`; light workspace headings are navy `#10264A`, with slate
`#5B6B82` supporting text. Dark themes resolve these aliases to light text.
Entity identities, authored tag colors and semantic statuses keep their meaning.

Required metadata, chart annotations and explanations need at least 4.5:1
contrast at normal text sizes. Verify `--fg-muted` and semantic badge pairs against their actual surfaces;
the role definitions record the corrected contrasting combinations.
Disabled controls are distinct from enabled supporting information.

### Typography rules

- Use sentence case for UI headings, buttons and navigation; preserve proper names and acronyms.
- Reserve uppercase for short overline labels.
- Let long entity names wrap; do not impose arbitrary title character limits.
- Keep reading copy to a comfortable measure and preserve full text access in dense rows.
- Keep the same role hierarchy across desktop, mobile, light and dark modes.
- Reuse existing typography primitives in `tokens.css`, theme roles in `themes.css`, and shared components; never reference undefined tokens.
- Use tabular numerals for comparable metrics where supported.

## 5. Spacing and layout

### Spacing scale

Use an 8 px base grid with a limited 4 px option for compact internal spacing.

| Token        | Value | Use                               |
| ------------ | ----: | --------------------------------- |
| `--space-1`  |  4 px | Icon-to-label micro-spacing       |
| `--space-2`  |  8 px | Compact component spacing         |
| `--space-3`  | 12 px | Badge and compact control padding |
| `--space-4`  | 16 px | Standard internal spacing         |
| `--space-5`  | 24 px | Card padding and component gaps   |
| `--space-6`  | 32 px | Section sub-spacing               |
| `--space-7`  | 40 px | Large component separation        |
| `--space-8`  | 48 px | Section spacing                   |
| `--space-9`  | 64 px | Major page sections               |
| `--space-10` | 80 px | Large hero spacing                |

### Desktop grid

- All page content, including search and graph workspaces, uses the shared wide container: `--layout-container-wide` (`1680 px`). Catalogue pages use `MarketplacePage` to own the full-width hero and integrated breadcrumb. Its hero copy and body both use `MarketplacePageContainer` for the common cap and responsive gutters; dedicated layouts can reuse that container directly; nested views use its embedded mode. See [the shared layout principles](#5-spacing-and-layout).
- Wide-screen outer margin: `64 to 80 px`
- Standard desktop outer margin: `40 to 64 px`
- Tablet margin: `24 to 32 px`
- Mobile margin: `16 to 20 px`
- Columns: `12`
- Gutter: `24 px`

### Discover composition

See [Discovery and search](design-principles-discovery.md) for the landing page hierarchy, search proportions and supporting panels.

### Responsive behavior

- At widths below roughly `1024 px`, move the right rail beneath the main content.
- At tablet widths, use two cards per row.
- On mobile, use one card per row.
- Collapse the primary navigation into a menu on small screens.
- Keep search full-width and near the top of the viewport.
- Do not reduce body text below 16 px on mobile.

## 6. Surfaces, borders and elevation

### Border radii

| Token           |  Value | Use                         |
| --------------- | -----: | --------------------------- |
| `--radius-sm`   |   6 px | Badges and compact controls |
| `--radius-md`   |   8 px | Buttons and inputs          |
| `--radius-card` |  12 px | Cards and feature panels    |
| `--radius-pill` | 999 px | Filter chips and avatars    |

### Borders

- Default border: `var(--border-width) solid var(--border-default)`
- Hover border: use `--border-hover`; standard actions use `--focus-ring` on hover.
- Active or selected navigation indicator: `--navigation-active-indicator` or `--link-color`, according to the existing component.
- Divider: use `--border-subtle` or `--border-default` according to the existing component.
- Preserve semantic error borders and entity-specific accents instead of replacing them with interaction colors.

### Shadows

The default design uses very little elevation. Reuse the existing `--shadow-xs`
and the shared search, menu and dialog treatments rather than introducing a
second shadow scale. Reserve visible elevation for floating controls and overlays.

- Preserve the dedicated landing-search and navigation-panel shadows where used.
- Do not use pronounced card shadows in the default marketplace grid.

## 7. Iconography

- Use a single outlined icon family throughout the product.
- Recommended sizes: `16 px`, `20 px` and `24 px`.
- Use a stroke weight visually comparable to `1.5 to 2 px`.
- Resolve entity icons and their foreground/background colors through the shared entity visual registry and `EntityIcon`. Preserve each entity type's subject color in both themes, including inside breadcrumbs.
- Do not mix filled, outlined and illustrated icons in the same interface.
- Every icon-only button must have an accessible name and tooltip.
- Icons should support comprehension, not replace essential labels.

Asset records use their physical type consistently across browsing, search, product membership, selection and contract previews: Tables use a table glyph, Schemas and Databases use a database glyph, and Reports use a report-document glyph. General Data Asset navigation and collection headings retain the collection icon. Shared entity styling continues to provide theme colors and sizing.

## 8. Navigation

### Top navigation

Primary navigation follows registered routes and permissions. Main destinations include:

- Discover
- Domains
- Data products
- Use cases

Personal destinations include:

- My requests
- My tasks
- Help
- Profile

### Navigation styling

- Navigation height: `68 px`
- Use existing navigation typography tokens. Shared page navigation uses weight 500 for inactive items and semibold for the selected item.
- Workspace navigation uses the navy/slate hierarchy in light mode and the corresponding light neutral/link colors in dark mode.
- The global navbar uses the same brand treatment on Discover and catalogue pages: `--navigation-active-indicator` supplies the orange selected underline, and `--navigation-hover-text` / `--navigation-hover-background` supply the theme-aware orange hover palette. More and its destinations share these roles; entity icons keep their identity colors.
- Shared page-navigation underlines use `--link-color`; preserve existing selected-state semantics.
- Horizontal item gap: `28 to 36 px`
- Logo area separated by a subtle vertical divider

### Rules

- Keep top-level navigation to approximately four to six items.
- Do not mix user actions with marketplace content navigation.
- Make the current location visible.
- Support browser back behavior and deep linking.
- Workspace breadcrumb text, separators, home icons and current-location indicators use the scoped breadcrumb palette. Entity icons retain their own registry colors; do not apply a blanket SVG color override.

### Section directory link

- Keep the More dropdown's section divider separate from the View all sections
  link. Give the link the same rounded hover surface and balanced internal
  padding as other dropdown entries, with visible keyboard focus in both themes.

## 9. Buttons

### Primary button

- Background uses the configured primary-action color for deliberate final Create, Save or Confirm actions.
- Text: `#FFFFFF`
- Hover and active states use the corresponding action tokens.
- Height: `44 px`
- Horizontal padding: `20 px`
- Radius: `8 px`
- Font: `14 px`, weight 600

### Secondary button

- Standard workspace actions, including Edit business term, use the `marketplace-action-button` pattern and `--standard-action-*` aliases.
- Light background: white; text: `--workspace-navy` (`#10264A`); border: `--workspace-slate` (`#5B6B82`).
- Hover: use `--standard-action-hover-background` and the focus-colored border; active: use `--bg-hover`.
- Keyboard focus: visible `--focus-ring` outline with the existing focus width and offset.
- Disabled: use neutral border, subtle background and secondary text without reducing the entire control's opacity.
- Dark mode: use the themed surface, text and outline values from [the color system](#3-color-system) rather than fixed light-theme colors.
- Keep standard actions neutral even inside photographic heroes. Filled orange remains reserved for deliberate primary actions, not every available action.

### Tertiary or link button

- Transparent background
- Text: the current theme's `--link-color`
- Optional arrow or chevron
- Underline on hover when appropriate

### Destructive button

- Use only for irreversible actions.
- Use the existing semantic danger foreground/background pairing in both themes.
- Require confirmation for consequential actions.

### Button labels

Use concise, action-oriented labels:

- View product
- Request access
- Publish product
- Save changes
- View all domains
- Get support

Avoid vague labels such as Submit, Continue or Click here when a specific action is known.

**Primary does not mean orange by default.** Use semantic button variants in the existing shared Vue control system:

| Action                        | Default appearance                                                   | Examples                                                      |
| ----------------------------- | -------------------------------------------------------------------- | ------------------------------------------------------------- |
| Standard contextual action    | White or neutral surface, navy label/icon, subtle slate/navy outline | Edit, Manage tags, Manage ownership, Add relationship, Assign |
| Secondary / dismissive        | Neutral/ghost                                                        | Cancel, Close, Back                                           |
| Create or workflow initiation | Usually neutral outlined; promote only if clearly warranted          | Create Data Use Contract, Create Data Product                 |
| Single final confirmation     | Filled orange _permitted_, not automatic                             | Save changes, final Create/Confirm                            |
| Destructive confirmation      | Semantic danger treatment                                            | Delete, archive when destructive, remove assignment           |
| AI action                     | Neutral with existing AI icon                                        | Propose with AI                                               |
| Navigation                    | Navy text or understated ghost                                       | Open, View details                                            |

Avoid multiple competing orange buttons in one view. Keep the landing page's approved button treatments unchanged. Actions relocated into a header must retain existing permissions, handlers, disabled/loading states and confirmations. Hover, focus, pressed and disabled combinations require accessible contrast: do not permit dark-on-dark or light-on-light text.

## 10. Forms and controls

### Input fields

- Height: `44 px`, or `48 px` for prominent forms
- Border: the existing field border role
- Radius: `8 px`
- Background: the existing field surface role
- Text: the shared control role; use 16px for reading-sized inputs
- Label: `14 px`, weight 600
- Help text: the shared caption/metadata role and readable supporting foreground
- Error text: the shared caption/metadata role and semantic error foreground

### Select controls

- Match input sizing and border treatment.
- Use a clear downward chevron.
- Do not rely on placeholder text as the only label.

### Checkboxes and radio buttons

- Minimum visual size: `20 × 20 px`
- Selected color: the existing semantic interaction role for the surrounding theme
- Maintain a large clickable label area.

### Validation

- Validate after meaningful interaction, not immediately on an untouched field.
- Place errors close to the problematic field.
- Explain how to fix the issue.
- Use an error icon and text as well as color.

### Entity editor composition

Business-term, domain, and user editors share one broad form/context-rail pattern. Labels sit above fields. Name, definition/description, and tags can span the form; shorter fields pair in two columns. Owner selectors display avatar, name, and role/context where available.

Group longer forms into named sections separated by subtle rules. Required indicators accompany accessible required semantics. Optional fields and validation hints are explicit. Character counters reflect real validation limits. Tags are removable neutral chips with a brand-colored add action.

Cancel and Save changes sit at the bottom-right after a divider. Save uses the filled primary-action treatment and shows pending/success/error feedback. Preserve user input after validation or request failure. The rail contains read-only entity information, a supportive guidance card, and related links.

## 11. Shared composition and feedback

Use one shared header and approved logo asset. Navigation reflects available routes and permissions. Keep product detail tabs separate from global navigation.

Entity introductions combine breadcrumb, icon/avatar, title, and short description. An eyebrow can identify the domain or edit context. Product actions align right on desktop and wrap below when space is limited. Introductory brand statements remain supporting elements rather than competing page titles.

### Ownership and relationships

Ownership is visible and consistent across selectors, tables, and detail rails. Display name is primary; organizational role or team is secondary. Relationship links combine outline icon, descriptive label, and directional arrow. Counts are supporting metadata.

Business-term relationships and glossary membership reuse this visual language.
Relationship graphs need their own interaction specification and must retain
readable labels, accessible alternatives and the shared palette; static mockups
do not establish graph behavior.

### Menus, dialogs and feedback

Where the screenshots leave details unspecified, extend the established language: theme-aware surfaces, subtle borders, restrained elevation, clear headings, deliberate primary-action emphasis, and clear dismiss/cancel controls. Do not invent an unrelated modal style.

Loading should preserve layout; empty states explain the next useful action; errors provide readable feedback and retry where appropriate. Destructive actions have explicit labels and confirmation where warranted. Menus and dialogs retain keyboard behavior, focus management, and sensible positioning.

Use one visible, accessible loading message per request. Collection result loaders
own initial loading feedback; toolbars wait for real counts. Cards sharing one
statistics request use placeholders and a single status message, not repeated
loading captions. Independent filter, history or related-content requests keep
their own scoped feedback.

### Tables

Use lightly tinted headers, thin separators, wrapping descriptions and quiet row
actions. Provide semantic column headers, announced sort direction, individually
named selection checkboxes and explicit entity links. Contain horizontal scrolling
within the table region on narrow screens rather than squeezing away information.

### Shared discussion authorship

`CommentThread.vue` renders both accountable author types through the existing shared comment card and `InitialsAvatar`. Human comments retain first/last names and their edit controls. External Agent comments show the configured name and a small token-styled **AI Agent** badge; the label communicates authorship, not verification. Agent IDs cannot satisfy the human edit-ownership check. Existing replies, spacing, timestamps, moderation, pagination and three-level visual indentation are preserved on every commentable entity. Plain-text Vue bindings remain escaped.

The API's normalized `author` comes from the server's joined User/ExternalAgent projection. Legacy human `author_id`/`author_name` fields remain; agent human IDs are null rather than fabricated. Disabled agents retain readable historical attribution. Backend grants and entity visibility remain authoritative. Generated TypeScript comes from FastAPI OpenAPI. Component tests cover mixed authors and escaped text, and Playwright exercises the existing Data Issue detail page at 1440/1920 light and 768/390 dark with cross-author replies and human editing. See the [comment tool contract and verification](../mcp.md#add-a-data-issue-comment-data_issue_add_comment).

## 12. Imagery

### Style

- Use authentic, calm imagery that fits the configured brand.
- Prefer landscape imagery with soft daylight and restrained saturation.
- Ensure text remains readable with an overlay or dedicated text area.
- Use imagery as a supporting brand moment rather than the main interface language.

### Hero treatment

- Shared entity detail headers derive a subtle 105-degree gradient from the existing entity icon color: a 6% tint at the start, a subtle tint at 40%, and the theme surface at 85%. Use a subject-tinted border and the shared card radius, with content-driven height. Dark mode blends into its own surface rather than white. Catalogue landing heroes and Discover remain unchanged.
- Image should occupy the right portion of the hero or appear as a full-width background with a pale overlay.
- Apply a white-to-transparent overlay behind text and search.
- Avoid placing important content over visually busy areas.

### Performance

- Serve responsive image sizes.
- Use modern image formats where supported.
- Add meaningful alternative text when the image communicates information.
- Decorative images should use empty alternative text.

## 13. Motion and interaction

### Motion principles

- Motion should confirm state changes and spatial relationships.
- Use subtle, fast transitions.
- Respect reduced-motion preferences.

### Timing

| Interaction                |      Duration |
| -------------------------- | ------------: |
| Hover and color transition |        150 ms |
| Card movement              |        180 ms |
| Menu open or close         |        200 ms |
| Modal transition           | 200 to 250 ms |

Suggested easing:

```css
cubic-bezier(0.2, 0, 0, 1)
```

### Rules

- Card arrows may translate 3 to 4 px on hover.
- Avoid card scaling because it can disturb the grid.
- Avoid decorative loading animations.
- Use skeleton states for content loading when useful.

## 14. Accessibility requirements

### Keyboard

- Every interactive element must be reachable by keyboard.
- Focus order must follow visual and reading order.
- Skip-to-content should be the first focusable control.
- Do not trap focus except inside an active modal.

### Focus

Use the existing `--focus-ring`, `--focus-ring-soft`, `--focus-width` and
`--focus-offset` tokens. A hover tint or selected surface alone is not a
keyboard focus indicator. Check focus against the actual surface in both themes.

### Semantics

- Use semantic headings in hierarchical order.
- Use landmarks for navigation, main content and supporting content.
- Use buttons for actions and links for navigation.
- Provide accessible names for icons and controls.

### Content accessibility

- Avoid insider terminology where plain language is available.
- Explain abbreviations on first use.
- Keep instructions concise and specific.
- Make error messages actionable.

### Color and contrast

- Validate every foreground/background combination.
- Do not use placeholder text as essential information.
- Do not use green, orange or red as the sole status indicator.

## 15. Content design principles

### Voice

- Confident
- Clear
- Human
- Helpful
- Concise
- Business-oriented

### Naming

- Use names that users recognise from business processes and outcomes.
- Avoid system names in primary labels.
- Apply consistent naming conventions across product cards and detail pages.

### Descriptions

A useful entity description answers:

1. What does the entity describe or contain?
2. What business purpose does it support?
3. For whom is it useful?

### Empty states

Every empty state should include:

- What happened
- Why it may have happened
- A useful next action

Example:

> **No matching data products found**
> Try a broader term, remove a filter or browse by domain.

### Dates and freshness

- Clearly distinguish Updated, Published and Last validated.
- Use a consistent date format across the marketplace.
- Avoid ambiguous labels such as Recent without a supporting date or timeframe.

## 16. Implementation and completion

Reuse existing shared components and runtime tokens before introducing a new
style. Historical conceptual token tables and CSS starter sets are superseded by
the implemented sources linked above; do not create parallel palettes or aliases.
Shared styles own recurring appearance; components own their layout and behavior.

A component is ready when:

- It uses documented design tokens.
- It supports default, hover, active, focus, disabled, loading and error states where relevant.
- It works with keyboard navigation.
- It passes contrast requirements.
- It works at mobile, tablet and desktop widths.
- It supports long labels and descriptions.
- It does not rely on color alone.
- It uses business-friendly language.
- Its analytics event and business purpose are understood.
- It has been reviewed in the context of a complete user journey, not only in isolation.
- Workspace changes preserve Discover's branded appearance and entity-specific icon colors.
- UI changes have been checked in the running development application at narrow and wide viewports in light and dark themes, including applicable hover, keyboard focus, disabled, loading, empty and error states. Compare screenshots with relevant references under `docs/design/` without overwriting those references.

### Final design test

Before releasing a page, ask:

1. Can a user understand the purpose of the page within five seconds?
2. Is the primary action immediately visible?
3. Can a user find data without understanding the underlying technology?
4. Are ownership, quality and access expectations clear?
5. Is every piece of visible metadata useful for the current decision?
6. Does the page still work with long content and on smaller screens?
7. Does the experience feel like one coherent marketplace rather than a collection of forms?

If the answer to any question is no, simplify and improve the hierarchy before adding more features.

Store validation screenshots, reports, comparisons and intermediate analysis in
the ignored project-root `test-results/` directory. Preserve original references;
these guides record lasting principles, not execution history.
