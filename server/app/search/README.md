# Extending Universal search

The API vocabulary is `SearchEntityType` in `schemas.py`. Each type has one
`SearchRegistration` in `registry.py`: its query builder, count field, supported
filters and lifecycle values. `ENTITY_TYPES`, `COUNT_FIELDS` and `STATUS_VALUES`
are derived compatibility views; do not maintain separate lists.

Builders in `queries.py` accept a `SearchContext` and return the common catalogue
projection, including relevance. Keep the family's existing publication and read
rules inside its builder. The checked service facade applies supported filters,
Tag scope, counts, facets, suggestions and pagination using that same query.
Global agent discovery must not bypass logical publication or human glossary
privacy. Anonymous discovery retains its separate approved public projections;
registering a type here never publishes it anonymously or makes it Tag-assignable.

To add a supported family:

1. Extend `SearchEntityType` and `SearchCounts` with the intended API contract.
2. Add or reuse a family builder and add one registration. Declare only filters
   backed by explicit stored context; Data Domain and Application Domain remain
   separate. Preserve the full result projection and deterministic ranking.
3. Regenerate browser contracts with the development API running:
   `cd client && npm run generate:search-types`.
4. Add one entry to `client/src/services/search.ts`'s `searchCategories`. Its
   generated type requires a label, result count key, scope slug, detail template,
   filter support, grouped presentation and Tag availability. Historic Discover
   aliases are optional metadata. Entity icons stay in the existing shared visual
   registry. Tags themselves remain supplemental Classification results.
5. Add focused keyword, visibility and navigation coverage. Run the validation
   commands required by the repository's `AGENTS.md` files.

`tests/search/test_search_registry.py` checks complete API/count coverage, the common
query projection and rejection of unsupported dimensions. Client route tests
check every registration's navigation, unique scopes and count keys. The
`satisfies Record<SearchEntityType, ...>` declaration catches a missing client
entry after contracts are regenerated.
