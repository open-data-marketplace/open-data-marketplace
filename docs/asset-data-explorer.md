# Asset Data Explorer

Open the shared Data Explorer workspace and inspector at `#assets/{id}?tab=explorer`. It loads only when selected and preserves the standard Asset hero, breadcrumb, maximum content width, other tabs and technical Lineage. Refresh and browser history restore the tab.

`GET /assets/{asset_id}/explorer` returns the authenticated `ExplorerGraph`, with `root_kind: asset` and the actual physical type on the root node. In public access mode, `GET /public/assets/{identity}/explorer` returns the public-safe graph. Both use the shared membership and registered Use Case traversal. Selecting a node does not fetch the graph again. All inspector context is in the authorized graph snapshot.

Only explicit mappings involving the exact selected Asset supply semantic context. Sibling implementations and a Table's Columns do not expand automatically. Column membership is direct when explicitly declared; table-only membership uses a **Column of** edge followed by **Included in**, with evidence explaining that individual Column exposure is unspecified. Authoritative publication column scope and exclusions remain enforced. Exact Product entries retain their own versions, and their registered Use Case links do not prove actual access. Root-only paths remain useful; limits fail explicitly rather than silently truncate.

Asset 2353 currently has a parent-table membership path to Product 21, with no explicit Logical or Business mapping. The existing Mortgage development data provides a populated Asset-root example; no catalogue records were added or changed.
