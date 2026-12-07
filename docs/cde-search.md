# Critical Data Elements in shared search

CDE discovery extends `app/search`'s existing SQL projection, ranking, grouped
previews, pagination, counts and facet queries. It adds no search engine, vector
index, database table or migration. CDEs match their canonical Business Term name
and definition, plus designation justification and business impact. Results use the
CDE's stable identity and link to `#critical-data-elements/{id}` rather than opening
the similarly named Business Term.

The projection returns scope (`Enterprise CDE` or `Domain CDE`), justification,
nullable designation-domain context, owner, criticality, lifecycle status and update
time using the existing SearchResultItem schema. Enterprise designations display
`All domains` without inventing a Domain ID. Nullable owners use an outer join so
unassigned designations remain discoverable.

CDEs support existing Domain, Owner and lifecycle Status filters. Status values
are `PROPOSED`, `APPROVED`, `RETIRED`; retired designations remain searchable as
historical governance content. Archived Business Terms and private Terms the
reader cannot access are excluded before counts, facets or pagination. Visibility
reuses `glossaries.repository.restrict_to_visible`. Domain filtering refers to the
CDE's designation scope, which can differ from its Term's glossary domain.

Shared `/api/search` now accepts `entity_type=critical_data_element`, and returns
`counts.critical_data_elements`. The generated TypeScript SearchResultItem and
SearchCounts types were regenerated from FastAPI OpenAPI with the existing
`generate-domain-type.mjs` script. The same projection is available to existing MCP
keyword search; CDEs have no new semantic index and retain their read restrictions.

Search Results displays a CDE tab, Content type checkbox, grouped preview section
and paginated rows. Scope, a gem icon and readable lifecycle badges distinguish
CDEs from their underlying Terms. The selected tab is kept horizontally visible
on narrow displays without moving the page vertically. Discover's search scope,
URL navigation and autocomplete suggestions also support CDEs. Existing Tag results
still include only their five supported assignment types, with a zero CDE count.

![Search results filtered to Critical Data Elements](screenshots/search-cdes-filtered.png)
