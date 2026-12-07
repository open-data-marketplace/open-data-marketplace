# Data Product Data Explorer

`#products/22?tab=explorer` opens the new Data Explorer tab within the existing Data Product detail shell. The tab loads lazily, preserves refresh and browser history, uses the shared maximum page width, and replaces the Overview rail with the Explorer inspector. Existing tabs retain their default behavior. Anonymous visitors use the existing sign-in action.

The authenticated `GET /data-products/{product_id}/explorer` returns the same `ExplorerGraph` used for Business and Logical exploration, adding `data_product` to its starting-kind enum. Product metadata, implementations, membership, exact version identities, and registered Use Cases reuse the shared traversal and projection. No schema migration or new sample records were required.

The selected catalogue entry remains the only Product in the graph. A managed Product uses its immutable current publication's declared Asset IDs; an unpublished entry uses explicit persisted membership. Directly included Assets remain visible without Logical mappings. Explicit published Entity/Table and Attribute/Column implementation mappings supply reverse semantic context; active Business representation mappings are filtered through existing Collection visibility SQL. Neither matching names nor shared Source Systems establish a link. Other implementations of the same logical concept and other Products sharing an Asset are not expanded.

A table-only association can show mapped Columns through explicit containment, labelled **Column of**, followed by **Included in** from the Table. That path does not establish individual Column exposure. Published column projection is authoritative and excludes other Columns from that path. Registered Use Cases belong to the exact Product ID and do not prove actual access.

Root-only and partial graphs remain useful. Existing 200-node, 400-edge and 1,000-row limits apply without silent truncation. Queries are bulk and bounded; inspector selection, pan and zoom do not reload the graph. Node highlighting and **How it connects** follow the evidence direction for both upstream and downstream selections. Product inspectors list included Assets and precise membership evidence. Product navigation uses the working `#products/{id}` route.

Product 22 currently contains five Assets with no explicit Logical/Business mappings or registered Use Cases, so those parts of its graph are empty. The existing Mortgage demo provides populated reverse paths for browser verification; no metadata was added or inferred for Product 22.
