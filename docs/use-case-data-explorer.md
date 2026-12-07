# Use Case Data Explorer

`#use-cases/13?tab=explorer` opens Data Explorer immediately after **Data products** in the existing Use Case detail page. It preserves the shell, maximum page width, selected subject, refresh and browser history. The Overview rail is replaced with the one Explorer inspector. Graph loading is lazy; node selection, zoom and Fit do not refetch it.

The authenticated `GET /use-cases/{use_case_id}/explorer` extends the shared `ExplorerGraph.root_kind` with `use_case`. Registered `DataProductUseCase` associations select exact Product entries; their current publication declarations or unpublished explicit Asset memberships feed the same bounded, bulk traversal as Product exploration. Physical implementation and Business representation remain explicit, level-preserving and visibility-filtered. Shared Assets and logical concepts deduplicate while each registered major entry retains its identity and declaration scope. Other consumers and unregistered Products do not expand into the graph.

Registration is metadata evidence and does not prove actual access. This graph uses registered associations, distinct from the existing contract-based Data products section. Root-only, partial and restricted graphs remain useful; configured node/edge/row limits fail clearly rather than silently truncate. No schema migration or new development records were required.

The Product inspector now derives its authorized UI action from the canonical `#products/{object_id}` route when a destination is present. This also repairs older graph snapshots containing `data-products/{id}` destinations, while HTTP API paths retain their correct `/data-products/...` prefix. Missing destinations remain hidden. Use Case inspectors list exact registered Product versions and their evidence.

Use Case 13 currently has one registered Product, ID 6, and three physical Assets. No Logical/Business representation is inferred from names or the Use Case's separate business-term context.

## Dynamic identities

The application does not hardcode the example record IDs. The current page supplies `useCase.id` to the Explorer adapter; the API loads that record and its persisted associations. Product inspector destinations use the selected node's `object_id` in `#products/${props.node.object_id}`. IDs such as 13 and 38 are documentation and regression-test examples, not runtime selection rules. Browser checks verified both Product 6 from Use Case 13 and Product 38 from the populated Mortgage example.
