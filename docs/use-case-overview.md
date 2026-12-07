# Use Case portfolio overview

## Architecture inspection and reuse

The previous `UseCasesOverview.vue` used `GET /use-cases`, offset/limit pagination,
name/recent sorting, 250 ms search debounce, Domain/Status/Type filters, URL state,
permission-controlled creation and the scoped Use Case assistant. Those APIs remain
available unchanged. The overview uses `EntityHero` with the shared Use Case vector artwork,
AppBreadcrumb, MarketplaceFilterBar/FilterDropdown, AppSelect, existing entity icons,
status badges, generated API types, persistent view state and the existing shell.
MarketplaceFilterBar gains an optional trigger-content slot; other pages retain its
original default rendering.

Use Cases own their domain, owner, lifecycle/type and the separate manual strategic
assessment introduced by `0106_use_case_strategy`. Business Values remain individual
`business_value` records: quantitative amounts use Decimal and a free-text unit;
qualitative benefits have neither amount nor unit. Recurrence is one-off or
monthly/quarterly/yearly. There is no realized-value field, currency conversion or
existing annual-value calculator. The maturity catalogue's registered-benefit metric
is a different definition and is unchanged.

Direct Product links use the unique `data_product_use_case` association, distinct
from Data Use Contracts. Products have no soft-delete flag; foreign keys remove
orphaned links on deletion. Authenticated catalogue readers can see all existing
Product lifecycle states. Anonymous Product visibility is Published-only under the
existing PublicVisibility policy. Data Quality exposure and contributor identities
respect those rules, including for contained/retired or unpublished entries.

The Cards/List Data Products count instead uses distinct Products in Data Use
Contracts, matching the Use Case detail's Data Products tab. A Product in several
contracts counts once, across all contract statuses; discovery-only links do not
count. All enabled signed-in readers see the same governed usage. Anonymous
counts are zero, matching the public detail endpoint, because contract usage is
not public. Counts are fetched in one batched query for the selected page, without
per-card requests. Direct-link Data Quality exposure remains a separate assessment.

Canonical DQ uses active checks, current-result pointers, execution state,
freshness, check weights, critical-failure overrides and the existing coverage/RAG
thresholds. Product quality averages valid direct-Asset scores and mean coverage.
The new SQL Product projection is the read-only counterpart of the canonical detail
calculation, uses shared scoring constants/RAG expressions, and has parity tests.
It does not load execution history, recalculate snapshots or write on catalogue reads.

## Endpoint and selection contract

New additive endpoints:

- `GET /use-cases/overview` — existing enabled-user authentication and catalogue reads.
- `GET /public/use-cases/overview` — existing public-entry policy and Product visibility.

The dedicated read response supplies page items, `total`, offset/limit and a
full-scope `summary`. It avoids per-card Product/benefit/DQ calls and leaves existing
list, detail, writes, business-value services and MCP contracts unchanged. No new
schema migration is required by the redesign; it depends on the existing strategic
assessment migration.

Each item includes the existing Case metadata plus safe domain/owner display names,
strategic metadata, `business_value_summary`, `linked_data_product_count`,
`data_quality_exposure` and a batched list of authorized `data_quality_products`.
Cards and List use this same response. Contributor links open existing Product
pages rather than a new investigation workflow.

Query parameters:

| Parameter               | Values                                                                                                                                   |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `search`                | Literal substring across name, description, objective, domain, owner, strategic justification/driver code/name, benefit name/description |
| `domain_ids`            | Repeated Data Domain IDs                                                                                                                 |
| `statuses`              | Repeated `proposed`, `active`, `retired`                                                                                                 |
| `types`                 | Repeated `offensive`, `defensive`                                                                                                        |
| `strategic_importances` | Repeated `critical`, `high`, `medium`, `low`, `unclassified`                                                                             |
| `strategic_drivers`     | Repeated registered driver codes                                                                                                         |
| `quality_statuses`      | Repeated exposure statuses below                                                                                                         |
| `business_values`       | Repeated `quantitative`, `qualitative`, `unregistered`                                                                                   |
| `sort`                  | `name-asc`, `name-desc`, `recent`, `importance`, `annual-value`, `quality`                                                               |
| `offset`, `limit`       | Nonnegative offset; 1–100 rows, default six                                                                                              |

Values are **OR within a dimension and AND across dimensions**. All ordinary and
derived filters apply before totals, KPIs and paging. Strategic driver predicates
use EXISTS; Product and benefit aggregates are independent so joining them cannot
multiply financial amounts or Cases. Distinct visible direct Products contribute
to Data Quality exposure across all lifecycle states eligible under the caller's
established visibility; they are not the contract-based Data Products count.

The browser preserves search, all filters, sort, page and Cards/List in URL state;
changes reset paging, search is debounced, prior requests are cancelled and stale
responses ignored. Additional-filter chips remain visible when More filters is
closed. Cards show six Use Cases per page; List shows up to 50. Switching view
returns to the first page and fetches the corresponding page size while preserving
search, filters and sort. Bookmarked pages use the selected view's page size.

### Sorting

Name uses database catalogue collation; descending affects the name only. Recent
uses updated time descending, then name. Importance orders Critical, High, Medium,
Low, unclassified. DQ orders risk, attention, unmonitored, healthy, no Products.
Every sort ends with stable name/ID tie-breakers as appropriate.

`annual-value` orders single-currency EUR yearly totals descending, with all other
currencies, mixed-currency totals and unavailable values last, then name and ID.
The control explicitly says **Annual value (EUR)**. There is no defensible common
numeric ranking of different currencies without conversion rules.

## Business Value policy

A card shows the oldest quantitative benefit by ID when available, otherwise the
oldest qualitative benefit. It displays the selected record's amount/unit and
recorded period, or qualitative name, with `+N more` for other benefits. This is a
deterministic display policy, not an importance ranking. Exact existing formatting
uses integer cents and now supports exact hundredths of a million. No numeric
aggregation or unit conversion happens in Vue.

Unregistered means **Business value not registered**, never zero. An explicitly
stored zero is displayed as zero. One-off and monthly/quarterly benefits retain
their recorded frequency and are not annualized. Wording is estimate/expected,
never realized; the model does not distinguish realized outcomes.

The portfolio annual KPI sums each eligible quantitative benefit exactly once:
explicitly recurring, **YEARLY**, with an exact supported financial unit `EUR`,
`USD` or `GBP`. Free-text units, symbols, one-offs, monthly/quarterly records and
qualitative benefits are excluded. This conservative initial policy does not infer
that a free-text unit is a currency.

If exactly one eligible currency occurs in the filtered selection, return its
amount and currency. If multiple occur, return an unavailable amount and reason;
there is no implicit FX conversion. No eligible benefits also returns unavailable.
Completeness requires every selected Case to have eligible value and no excluded
benefits. Otherwise a single-currency amount is visibly **Partial**. The response
reports eligible/excluded benefit counts and Cases without eligible value.
Qualitative-only Cases remain legitimate and can be strategically Critical;
partial financial coverage is not a strategic classification failure.

## Data Quality exposure policy

These categories describe potential dependency exposure, **not confirmed business
impact**. They reuse canonical Product RAG, without introducing frontend thresholds.

1. No visible direct Product links → `no_data_products` (**No Data Products**).
2. Any canonical Red Product → `at_risk` (**DQ risk**).
3. Otherwise any Amber Product → `attention` (**DQ attention**).
4. Otherwise any unknown/unmonitored Product → `not_monitored` (**Not monitored**).
5. Only adequately monitored Green Products → `healthy` (**DQ healthy**).

Monitoring gaps include no Assets, any Asset without a valid known assessment,
or aggregate coverage below the canonical minimum. Canonical Product Green may
permit partial Asset coverage; the Use Case still cannot be Healthy while that
gap exists. The contributor retains its actual canonical Green RAG and gap flag.
A fresh critical failure remains Red even when other evidence is missing.

`red_products + amber_products + green_products + unmonitored_products` equals
`total_data_products`. Green here means monitored Green. The separate, overlapping
`monitoring_gap_products` count preserves gaps even on Red/Amber contributors.
Red therefore takes precedence without concealing unmonitored dependencies.
Inactive checks, missing results, stale results and failed executions do not
establish Green. Product scoring reads only current result pointers.

## UI and visual contract

The approved image is preserved at
[the overview reference](design/use-case-overview-reference.jpg). Generated evidence
is stored separately. The layout keeps existing navigation, the existing hero
asset, a compact four-KPI strip, horizontal search/filters, result/view/sort toolbar,
three/two/one-column Cards and footer pagination. The alternate List is a semantic
eight-column table with contained horizontal scrolling.

The overview uses the shared banner header, full-size leading entity icon,
integrated breadcrumb inset and responsive content gutters used by the glossary,
Data Issues and Data Quality landing pages. Branding and page actions share the
desktop row and wrap below the title on narrow screens; the Use Case-specific
message and KPI strip are preserved.

Strategic importance is additional to Type and Status. Unclassified is **Not yet
assessed**. Driver codes sort alphabetically as in the existing assessment response;
the first displayed driver is not a priority claim. Additional drivers are available
through keyboard-operable disclosure. Dependency disclosures show the breakdown,
monitoring gaps and authorized Product links. The existing Ask AI and Create
permissions/navigation are preserved.

The UI has initial KPI/card/List placeholders, stable refresh, no-match/clear,
retryable API and metadata failures, unavailable KPI values after failure, and
truthful missing-value/dependency states. Theme tokens preserve light/dark contrast.
No example KPI values or alternate static page exist in production.

## Local real-API preview

Use an existing isolated, migrated `_test` catalogue containing the reference Use
Cases. The preparation script adds validation-only Products through shared
publication services, real DQ results, illustrative benefits and an independent
validation administrator; it does not reset a database or alter production seeds.

```bash
cd server
uv run --env-file /path/to/private-test.env python -m scripts.prepare_use_case_overview_ui \
  --test-database marketplace_strategy_test \
  --output /path/outside/repository/private-portfolio-fixture.json
```

The script refuses production and mismatched/non-test database names. Keep the
credential-bearing output private. Run FastAPI and Vite in development/reload mode,
then set `USE_CASE_OVERVIEW_FIXTURE` to that private file for the live Playwright
suite. Standard browser fixtures continue to cover the assistant/detail flows.

See [validation evidence and exact commands](use-case-overview-validation.md).
