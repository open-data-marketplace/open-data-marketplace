# How Marketplace is designed

Marketplace helps people find trusted data, understand its meaning, identify
accountable owners and connect Data Products with Business Terms, Domains and
Use Cases. The design makes these relationships understandable before exposing
the technical detail needed to manage them.

This document explains the design philosophy and indexes the original visual
references. Use [design-principles.md](design-principles.md) for shared UI rules
and its linked topic guides for feature-specific composition and interactions.
The [client styling guide](../../client/src/styles/README.md) explains CSS
ownership; [documentation guidance](../AGENTS.md) explains what belongs here.

## Design philosophy

### Discovery leads the experience

Search, clear Domain groupings and concise Product summaries help people find
useful data without understanding its storage platform. Detail pages then
explain meaning, ownership, governance and relationships. Administration supports
these journeys through permission-aware controls and progressive disclosure.

### Trust is explained through evidence

Ownership, certification, lifecycle, quality, freshness and access are separate
signals. Show their actual meanings and provenance without implying that a
discoverable Product is approved, that a contract is provisioned, or that an
unassessed Asset is healthy. Missing, unavailable and partial information must
remain explicit. Names, dates, counts and sample data in mockups are illustrative.

### One coherent Marketplace

Use a consistent horizontal shell, aligned content edges, shared entity headers,
controls, tables, ownership patterns and status treatments. Discovery, detail,
editing and authentication have different compositions within the same product.
Topic-specific needs should extend the shared language without creating a new
visual system for each page.

### Calm workspace, deliberate brand expression

Typography, spacing and subtle borders establish hierarchy. Workspace pages use
calm navy/slate interactions and theme-aware surfaces. NN orange identifies the
brand and selected deliberate actions; Discover retains its approved photographic
and orange composition. Entity identity and semantic outcomes retain their own
colors. Photography and decorative motifs support discovery; dense governance
workspaces prioritize readable content.

### Accessible across contexts

Design for keyboard operation, visible focus, meaningful semantics, readable
contrast and long real-world content. Narrow layouts preserve information through
wrapping, stacking and local table scrolling. Light and dark themes express the
same hierarchy through semantic roles. Neither a desktop mockup nor a historical
color choice overrides accessibility.

## Typography

The running Data Products overview (`#products`) and Product detail
(`#products/22`) establish the approved workspace typography baseline. Use the
shared role hierarchy across page families while preserving Discover and
authentication display compositions. Exact sizes, weights, leading, colors and
token mapping live in [shared typography principles](design-principles.md#4-typography).

## Applying the design

Start with the shared principles, the relevant topic guide and the closest
original reference. Reuse existing components and semantic tokens before adding
styles. Follow current UI/API contracts for behavior, data and permissions; a
mockup does not introduce a feature or establish a business rule.

Original references guide composition and visual intent. The documented shared
workspace and typography contracts resolve differences between older concepts
and the approved application. Extend unspecified states using the same language
rather than copying sample values or inventing controls.

Use the [topic guide index](design-principles.md#topic-specific-design-principles)
to find detailed instructions. Publication architecture remains in the separate
[Data Product publication contract](../../server/app/data_products/README.md#5-apply-one-publication-policy-across-all-channels).

## Reference pages

These reference designs guide visual consistency. The generic Marketplace
mockups illustrate layout and interaction states using sample data. The
screenshots in the user guides illustrate the implemented application.

| Reference                                                                  | Surface              | Key design ideas                                                                                                                      |
| -------------------------------------------------------------------------- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| [Welcome](welcome.png)                                                     | Landing page         | Branded discovery hero, search shortcuts, featured content, and recent activity.                                                      |
| [Data Domain Quality](data-domain-quality-reference.png)                   | Domain discovery     | Three-column Data Domain tiles with aggregated Data Quality status, coverage and status filters.                                      |
| [Data Quality score explanation](data-quality-score-popover-reference.png) | Quality inventory    | Compact anchored score explanation, current check outcomes and measurements, and an Asset quality deep link.                          |
| [Data Quality checks](data-quality-checks-reference.png)                   | Quality inventory    | Shared Data Quality hero, check-count cards, filter rail, measurement trends and historical evidence.                                 |
| [Data Asset quality inventory](data-assets-quality-reference.png)          | Asset browsing       | Quality indicators and a compact catalogue.                                                                                           |
| [Product quality detail](data-product-quality-reference.png)               | Product detail       | Main content, ownership and quality context.                                                                                          |
| [Data Issue finder](data-issue-finder-reference.png)                       | Issue linking        | Search, result selection and resolution preview.                                                                                      |
| [Domain quality detail](approved-reference.jpg)                            | Domain detail        | Quality inventory beside maturity context.                                                                                            |
| [Brand appearance](branding-appearance-reference.png)                      | Settings             | Brand configuration and preview.                                                                                                      |
| [External agent permissions](mcp-permissions-reference.jpg)                | Settings             | Permission categories and tool selection.                                                                                             |
| [Use Case overview](use-case-overview-reference.jpg)                       | Portfolio            | Strategic context and compact result cards.                                                                                           |
| [Product publication](product-detail-reference.png)                        | Product detail       | Publication, ownership and release information.                                                                                       |
| [Product YAML viewer](yaml-viewer-odps-reference.png)                      | Declaration viewer   | Read-only release declaration.                                                                                                        |
| [Data Contract workspace](data-contract-reference.jpg)                     | Contract review      | Schema and review context.                                                                                                            |
| [Contract YAML viewer](yaml-viewer-odcs-reference.jpg)                     | Contract viewer      | Read-only versioned declaration.                                                                                                      |
| [Product declaration comparison](../contract-yaml-changes.md)                    | Release comparison   | Viewer behavior and an application illustration.                                                                                                     |
| [Contract declaration changes](data-use-contract-changes.png)              | Contract comparison  | Revision comparison.                                                                                                                  |

Preserve these supplied mockups and original designs, including Welcome. They
are different from application screenshots that illustrate user documentation.
Artwork, navigation labels, sample people, dates and counts can vary between
mockups; use one approved shell and real application data.

## Validation and maintenance

Validate rendered changes in the development application at wide, intermediate
and narrow widths, in light and dark themes. Check long content, keyboard focus,
hover, disabled controls, loading, empty and error states as applicable. Compare
with the relevant original reference and report intentional differences and
checks that could not run. Follow the repository validation requirements.

Store screenshots, comparisons, logs, benchmarks and intermediate analysis under
the ignored project-root `test-results/` directory. Never overwrite original
references with implementation captures. Keep these guides focused on lasting
intent and current rules; update the shared or topic guide that owns a rule
instead of appending another task history to this overview.
