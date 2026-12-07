# Design principles: Domains

Data Domain discovery and stewardship; Application Domain navigation and technical responsibilities.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Data Domain cards

### Purpose

Domain cards provide a fast, business-friendly way to browse groups of data products.

### Anatomy

- Domain icon
- Domain name
- Short scope description
- Number of available products
- Forward arrow

### Visual specification

- Minimum height: `128 px`
- Padding: `20 to 24 px`
- Background: the themed surface token
- Border: the shared default border token
- Radius: `10 to 12 px`
- Title: `18 px`, weight 600
- Description: shared small-text typography and secondary foreground
- Product count: shared metadata typography and primary foreground
- Icon container: `52 × 52 px`

### Interaction

On hover:

- Border uses the existing themed hover role
- Background uses the existing subtle hover surface
- Arrow moves 3 to 4 px right
- Transition duration: `150 to 200 ms`

On keyboard focus:

- Show the shared theme-aware focus ring.

### Content rules

- Keep descriptions to two lines.
- Use meaningful, parallel language across domains.
- Do not use generic text such as “data domain” when a clearer scope is available.
- Do not imply that a user has access merely because a product is discoverable.

## Data Domain information hierarchy

1. Domain name and purpose
2. Domain owner and key contacts
3. Search and filters scoped to the domain
4. Featured and available data products
5. Related terms, use cases and quality insights

## Data Domain discovery counts

Domain discovery tiles show Data Product, Use Case and Business Term counts. Business Term totals combine the Domain's readable glossaries; unavailable counts are omitted with a retry message rather than shown as zero.

## Data Domain browsing

Domain browsing uses large search, compact filters, a count, list/grid controls, and a spacious table. Rows combine entity icon, description, owner avatar/details, counts, status, and actions. Pagination sits beneath the table.

Data Domain detail tabs retain their subject in the hash query, for example
`#domains/10?tab=business-terms`. Overview uses the base Domain URL. Reloading,
sharing a link, and browser Back/Forward restore the available section without
refetching the Domain on tab changes. Unavailable or unrecognized sections fall
back to Overview; leaving an unsaved subdomain editor still requires confirmation.

## Single-Domain filters

Domain filters on Business Terms and Business Layer items, Critical Data Elements,
Data Use Contract listings and requests, My Tasks, Audit Explorer, Users and Source Systems opt into
`AppSelect` tree mode. They reuse the compact searchable tree's hierarchy,
independent disclosure, ancestor-aware search and responsive rows. Native radio
controls preserve each screen's single-Domain contract: selecting a parent selects
that exact Domain, not its children, and the menu closes immediately. The existing
All domains choice clears the filter. Facet-only ancestor paths remain visible but
cannot introduce previously unavailable filter scopes. Other `AppSelect` controls
retain their flat presentation.

Users and Source Systems retain their existing compact overview filter triggers
through `MarketplaceSelectFilter`; only the opened Domain menu changes. Source
Systems joins its existing options with canonical Domain metadata for parent links,
retaining the separate Enterprise Shared Capability choice and existing filter values.
Opened single-Domain trees have at least the shared filter-rail width where space
permits, clamped to the viewport; narrow overview triggers keep their existing size.

The single-selection adapter and optional picker content load on demand, so the
hierarchy does not become an eager dependency of flat selects.

## Domain stewardship

The Domain Stewards view keeps the shared domain breadcrumb, hero, and underline tabs, then presents the roster in a broad bordered surface. Place a concise heading and description opposite the primary Add steward action. Search and role filtering sit directly above the table; keep them aligned in one row on wide screens and stack them when space is constrained.

The roster identifies each person with an initials avatar, display name, and email, followed by a role badge, assignment date, and permission-aware action. The Domain Owner is a distinct, non-removable row; assigned Lead Data Stewards and Data Stewards can be removed only by users authorized for that Domain. Adding a person and role uses a focused dialog, and removal requires confirmation. Keep loading, retryable error, empty, no-results, and success feedback within the stewardship surface.

Keep the reference's calm table treatment: lightly tinted header, thin row dividers, restrained role badges, outlined destructive actions, and a compact results count with circular previous/current/next page controls. At narrow widths, preserve readable row content with horizontal table scrolling rather than squeezing or hiding columns. The screenshot includes Department and owner-added-date examples; display such fields only when real, relevant model data exists. Do not fabricate organizational metadata or an assignment date for the Domain Owner.

## Domain deletion confirmation

- Use a styled HTML dialog, not a browser confirmation. Name the selected domain and explain descendant deletion, preserved users, cleared domain assignments, and that deletion cannot be undone.
- Focus Cancel initially; allow Cancel or Escape to dismiss without deleting. Use an explicitly labeled Delete domain button for confirmation.
- Disable both actions and prevent dismissal while deletion is pending. Keep failures visible inside the dialog for retry, and refresh the domain list after success.

## Application Domain landing page

- Reuse the shared photographic Application Domain hero, integrated breadcrumb,
  entity icon, banner heading and brand statement used by other landing pages.
- Keep the administrator-only Create application domain action in the hero with
  shared primary-action styling. Search, Map/List controls, ownership filters
  and expansion controls sit below the hero; the taller explorer remains unchanged.
- Map-card expansion controls stay circular with centered chevrons in expanded
  and collapsed states, overriding generic button padding and minimum height.
- Anonymous visitors see direct source-system totals on the map and in the List
  view's Source systems column. Failed source reads show Unavailable rather than zero.
  Domain Overview
  combines a five-source preview and the existing Data custodians list; dedicated
  Source systems and Data custodians tabs show only their corresponding list.
  Source systems use bounded pages with independent loading, empty, error and retry
  states. Public source summaries expose identity, type and active status only,
  never connection settings, credentials, internal URLs or operational history.

## Application Domain technical responsibilities

The existing Application Domain contact panel supports Data Custodians and Data Engineers together, under **Responsibilities**, preserving the existing `custodians` deep links. Both use the established person selector, role filter, status badges, submission/error states and removal confirmation. Only the exact owner and administrators see assignment/removal controls. Data Engineer help text explains assigned-domain and descendant Asset metadata scope without underlying data access. Both roles remain individually visible and removable when assigned to one person. Reuse existing layout and theme tokens across desktop, tablet and mobile.

## Related documentation

See [Data Domains](../data-domains.md) and [technical responsibilities](../data-engineers.md) for current scope and permissions.
