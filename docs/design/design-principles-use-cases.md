# Design principles: Use Cases

Portfolio cards and lists, strategic assessment, filters and governed detail sections.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Portfolio overview

Use [the approved overview reference](use-case-overview-reference.jpg) as the
visual source of truth. Keep the existing shell and green/gold Use Case artwork;
place a compact four-KPI white strip below the title/brand statement, then a
horizontal search/Domain/Status/Importance/More-filters row, Cards/List and sort
controls, a dense three-column desktop card grid and footer pagination.

Cards show the independent importance, existing Type/Status, title, first
alphabetically ordered driver with accessible additional drivers, two-line
narrative, a stored benefit summary, distinct visible direct Product count and
potential DQ exposure. List reuses all server facts in a responsive semantic table.
Do not infer importance from benefit amounts or DQ colors in Vue. Preserve exact
Product visibility and permission-controlled Ask AI/Create interactions.

Use shared typography, orange/navy/entity/semantic tokens and the existing hero
asset. Maintain two columns on tablet and one on mobile, both themes, keyboard
filter/disclosure operation and contained table overflow. Show explicit missing,
unavailable and partial states. Reference numbers, lifecycle states and ordering
are illustrative: real API data and the declared backend sort are authoritative.

The overview hero's leading icon uses the brighter Use Case primary orange in
both themes; retain its soft background and the themed colors of card and metadata icons.

The [overview contract](../use-case-overview.md) defines aggregation and display
policies; the [overview reference](use-case-overview-reference.jpg) guides the visual composition.

Empty results use a centered, muted search icon, compact heading, secondary
guidance and a separated Clear filters action. Keep the action disabled when
there is no search or filter to clear, and use semantic surfaces in both themes.

## Strategic assessment

The Create/Edit form includes a Strategic importance section using AppSelect and a labelled checkbox multi-select
fed by the registered driver catalogue. Describe the selected importance and make
justification visibly and accessibly required for High/Critical. Keep the full
draft on validation/API errors; catalogue failures offer Retry without clearing
saved selections. Context generation changes only the existing three narrative
fields and must not infer strategic importance.

On detail, place a compact strategic card after Key information, separately from
the Business Value card. Show Critical (danger), High (warning), Medium (info),
Low (neutral) or Not yet assessed (gray) with textual labels. Present motivations,
justification, assessment date and the linked actual assessor without inventing
missing values. Reuse shared card, typography, spacing, theme and badge tokens;
collapse the metadata grid on narrow screens and retain keyboard checkbox focus.
Architecture, API filters, governance and migration behavior are documented in
[Use Case strategy](../use-case-strategy.md).

## Governed detail sections

- Keep the current Marketplace navigation and entity route. The hero and main
  cards align in a wide main column, with supported related information on the
  right. Stack columns on tablet/mobile; let tables scroll internally.
- Use accessible tabs to switch content: Overview retains the full summary;
  Data use contracts and Data products each show only their corresponding
  section, without the overview sidebar. Keep the hero visible and preserve
  table pagination on tab changes. Support arrow keys, Home and End with
  selected-tab state and associated tab-panel semantics.
- Key information uses real owner/domain/status, business objective and
  expected value. Do not invent dates, categories or documents to fill the
  reference.

- Embedded contracts and governed products use server-side pages of five.
  Contract purpose clamps to two lines with full text available on focus/title;
  product chips reuse the DUC overview overflow pattern and status mapping.
- Product counts are distinct products through readable DUCs, not direct
  discovery associations. Explain visibility so empty results do not imply
  the user has access to every contract.
- Related Business Terms use the existing readable relationship. Omit audit
  timelines until a relevant audit source exists; personal browsing activity
  is not a lifecycle history.

## Search and filtering

- Keep Domain, Status (Proposed, Active, Retired) and Type (Offensive, Defensive)
  distinct from strategic importance, drivers and Data Quality exposure. Do not
  replace lifecycle with a boolean Active attribute or invent a tag filter.
- Search and filters run server-side before totals, KPIs and pagination.
  Categories combine with AND and values within each category with OR. Use the
  current [overview contract](../use-case-overview.md#endpoint-and-selection-contract)
  for searchable fields, filter values and supported sorts; name, recent,
  importance, annual value and quality sorts retain their documented tie-breakers.
- Preserve search, filter, sort, page and Cards/List state in the URL. Changes
  reset paging, pending search is debounced, and stale responses are ignored.
  View changes retain search/filter/sort choices and use the target view's page size.
