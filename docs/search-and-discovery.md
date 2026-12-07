# Search and Discovery

[Marketplace guide](README.md) → Search and Discovery

Search brings together the catalogue's business and technical descriptions. Use it when you know a name, a concept or part of a technical identifier. Use [Ask the Agent](agentic-chat.md) when you want to explain a need, compare possible answers and ask follow-up questions.

In public access mode, guests can read and search descriptions of publicly discoverable Data Domains, including the Domain overview, detail pages and Markdown documents. Existing catalogue visibility rules and the private-mode sign-in requirement remain unchanged.

## Start a search

Search results use the shared banner-header spacing and identity-icon size. The search icon and title start at the same height and share the breadcrumb's responsive inset; Tag and Classification discovery retain their scoped detail headers.

The top navigation measures the available space and keeps destinations in their configured
order. Links that do not fit move into **More**, retaining their icons, descriptions and
section headings; they return to the bar when space increases. **More** is hidden when all
destinations fit and highlights when it contains the current page. On narrow screens, open
the existing navigation toggle, then **More** to browse the destinations. Escape closes
**More** and returns focus to its button; choosing a destination or clicking outside closes it too.

The navigation **Search Marketplace** button opens the same search categories as Discover. Both search fields offer scoped suggestions: use the arrow keys and Enter to open a highlighted record, Escape to close suggestions, or submit without a highlighted suggestion to see full results.

Enter your wording in the marketplace search field and submit it. Where a search scope is offered, choose the relevant category or **All**. Suggestions can help you open a matching record directly. Submitting the query opens the results page, where you can refine it further.

The discovery search scope uses a thin focus outline when selected or opened,
keeping keyboard focus visible without a heavy border or glow.

Catalogue filter-bar searches and searches inside filter dropdowns use a thin,
theme-aware focus border without an outer outline or glow.
The Glossaries and Business Terms filter searches use the same restrained focus
treatment.

Start with the language likely to appear in the catalogue: a product name, business definition, Use Case objective or Asset name. If results are poor, try a shorter phrase, a known synonym or a technical identifier. This search uses catalogue keyword matching; it does not use the agent's semantic ranking.

![Live search results for customer, grouped by content type with filters and counts.](screenshots/search-and-discovery.png)

_Real catalogue keyword results for customer. Counts reflect the demonstration environment._

## Choose the right result category

| Category            | What a match represents                                                                         |
| ------------------- | ----------------------------------------------------------------------------------------------- |
| Data Assets         | A technical object, such as a table or column.                                                  |
| Data Products       | A curated offering combining metadata, ownership and linked content.                            |
| Business Terms      | Definitions within their readable glossary context.                                             |
| Domains             | Business areas and their governance context.                                                    |
| Use Cases           | Scenarios, objectives and intended business value.                                              |
| Glossaries          | Collections of shared business vocabulary.                                                      |
| Logical Data Models | Published model containers, matched by name, code or description.                               |
| Logical Entities    | Published concepts, matched by name, code or definition, with their Model context.              |
| Logical Attributes  | Published Attributes, matched by name, code or definition, with Entity and Model context.       |
| Business Rules      | The highest version of each Rule, matched by name, code, stable Rule identifier or description. |
| Users               | People and ownership context; this results category is available to administrators.             |

**All** groups results by content type. Open a category tab to concentrate on that subject and page through its results. Counts describe the returned search scope; they are not an inventory of every record in the application.

Collections share the Glossaries search category. Collection suggestions are labelled
**Collection** and open the Business layer Collection with its Objects and Attributes;
ordinary Glossaries continue to open their Business Terms. Full search results use
the same destinations as suggestions.

Logical content and Business Rules require sign-in. Logical results and suggestions include only published records whose parent Model and Entity are also published. An Attribute opens its own detail page and shows its code, Entity and Model, for example **CUSTOMER_ID · Customer → Party model**. Identically named concepts in different Models remain separate results.

Business Rules show their code, version, governing Data Domain and lifecycle. Search selects the highest version per stable Rule identifier before applying wording or filters, including when that version is Draft or Retired. Earlier names, descriptions and lifecycle states do not bring historical versions back into results; open a Rule’s version history to inspect them. Suggestions use the same latest-version selection and include version context.

## Narrow the result set

Available filters include content type, **Data Domain**, **Application Domain**, Source System, status and owner. Data Domain means governance ownership. Application Domain uses the Logical Data Model’s explicit application assignment, or a Data Asset’s Source system assignment; a physical mapping does not transfer either assignment to a logical concept. The two filters use separate IDs and URL parameters (`domain_ids` and `application_domain_ids`), even when their numbers happen to match. Selecting both requires both assignments to match. Business Rules have explicit Data Domain ownership and do not acquire an Application Domain through their applicability links.

Application Domain filtering is available for authenticated logical and Asset discovery. Anonymous projections do not expose that filter context; supplying it returns no public matches rather than reinterpreting it as a Data Domain.

Publication and read authorization are applied before keyword matching, suggestions, counts and facets. Disabled human accounts cannot call the underlying search services, private glossary content retains its existing read rules, and logical children require published parents.

Available filters include content type, Data Domain, Application Domain, Source System, status and owner. Their applicability depends on the selected category. For example, Source System filtering is relevant to technical Assets, while domain and owner context apply to business records. Do not assume every filter is meaningful for every category.

1. Choose a category or content types.
2. Select the available domain, source, status or owner filters that match your need.
3. Review the result count and records after the filters are applied.
4. Clear selections if the scope becomes too restrictive.
5. Use pagination to inspect further results within a category.

Filter-option search helps find a label within a long filter list. It is distinct from changing the main catalogue query. Changing category clears filters that do not apply there—for example, switching from Business Rules to Logical Attributes clears Owner and lifecycle selections. Search pages retain query and scope in their navigation state, so a link can help a colleague repeat the search. Results still depend on that colleague's current permissions and catalogue contents.

The Data Domain filter uses the compact searchable hierarchy, including subdomains.
Counts beside each Domain are the search response's own facet counts for the current
wording and refinements, not catalogue-wide totals or sums of child counts. Searching
within this tree retains matching subdomains' ancestor paths without changing those
counts. Ancestors absent from the bounded search facets are disabled context without
a fabricated count. Domain checkboxes remain independent: selecting a parent filters
that exact Domain only, and selecting children does not automatically select their parent.

## Assess a result

Open a record and verify its definition, domain, owner, state and linked context. A term named Customer in one glossary may express a different scope from a term with the same name elsewhere. Likewise, a technical column match does not establish that its containing product is suitable for a particular business use.

Follow [Business Terms](business-terms.md), [Data Products](data-products.md) and [Data Assets](data-assets.md) for detailed assessment. Open an owner's profile to inspect recorded responsibilities and related content; ownership alone does not prove editing authority.

## Understand missing and different results

Search applies the application's read rules. Private glossary content and other unreadable records may be absent. Retired or archived content may also behave differently from current discovery content. A missing result is not proof that the organisation has no such data.

The agent combines semantic and keyword evidence for its supported entities, while global search supports additional content categories. Their ordering and coverage can differ. See [Semantic Indexing and Retrieval](semantic-indexing.md) for eligibility and freshness.

If results cannot load, retry after checking your session. If no records match, remove filters and try known catalogue wording. See [Troubleshooting](troubleshooting.md#search-and-agent-answers).
