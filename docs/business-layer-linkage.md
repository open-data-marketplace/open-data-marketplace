# Business layer Linkage API

Use `GET /business-terms/{term_id}/linkage` to follow how a Business Term
is represented in a Logical Data Model and implemented in physical Data
Assets. The authenticated read starts from the stable Business Term ID.
Use the separate Explorer projection for Product membership and registered
consumption.

## Persisted evidence and semantic levels

| Starting kind | Representation table | Logical kind | Implementation table | Supported physical kinds |
| --- | --- | --- | --- | --- |
| `business_object` | `business_object_logical_entity_mapping` | `logical_entity` | `logical_entity_asset_mapping` | `table`, `view` |
| `business_attribute` | `business_attribute_logical_attribute_mapping` | `logical_attribute` | `logical_attribute_asset_mapping` | `column` |

These tables and canonical physical types already exist. There is no persistence gap. Custom Asset types have no semantic-level classifier in the current metamodel, so custom names cannot establish eligibility. Additional types need a verified level classification before they can enter this contract.

Only active explicit mapping assertions participate. Incorrect level combinations are ignored. Legacy `business_term_asset_mapping` rows never bypass the logical level. A published logical concept without an implementation remains visible; an unmapped root remains a complete graph containing one business node. Other business concepts sharing downstream nodes are not expanded.

Parent Entities and Tables/Views are context, never inferred mapping nodes or edges. Physical namespace context follows at most three existing `contains` relationships, reusing the technical lineage context resolver with an explicit row limit. Source context follows `Asset.source_system_id`. Names, datatypes, qualified-name parsing and shared Domains do not create assertions.

## Versioned response

The OpenAPI schema documents `BusinessLinkageResponse` with schema version `1.0`, and includes validated examples for both supported paths:

- `Collateral` (`business_object`) → `Collateral` (`logical_entity`, Mortgage Model) → `mortgage_collateral` (`table`).
- `Accepted collateral value` (`business_attribute`) → `Accepted value` (`logical_attribute`, parent Collateral in Mortgage Model) → `accepted_value` (`column`, parent mortgage_collateral).

In the attribute example, the parent Entity and Table are contextual summaries. They do not become extra graph nodes.

The response contains:

- `schema_version`, `root`, `nodes`, `edges`, `summary`, `completeness` and `limits`.
- Nodes with stable namespaced graph IDs, actual object IDs, typed semantic kinds, three-lane membership, root indication, codes where available, status and definitions capped at 500 characters.
- Lightweight Collection, Logical Model and parent Entity summaries, reusing existing browse references.
- Actual Asset type, qualified name, canonical datatype display, safe Source System summary and explicit parent/namespace context. Existing Asset and Source System summary schemas are reused; arbitrary metadata and connection configuration are excluded.
- Edges with persisted mapping table, ID and mapping type. For example, `represented_by:business_object_logical_entity_mapping:12` identifies assertion 12 independently of node names. Labels are `Represented by` or `Implemented by`.
- Distinct business, logical and physical counts, total nodes and edges, and counts by actual kind. Every edge resolves to nodes in the same response. Ordering uses stable identities rather than mutable names.

No cardinality, Data Product, Use Case, Business Rule, DQ Check, technical Data Flow edge or placeholder is returned.

## Authorization, completeness and limits

The existing `CurrentUser` dependency requires an enabled, authenticated human catalogue reader. The root uses the existing readable-Term/Collection policy; unknown and unreadable roots return the same controlled 404 response (`Business concept not found`). Generic Business Terms return the existing controlled 422 response rather than a fabricated graph.

Logical Models, Entities and Attributes must be published, including an Attribute's containing Entity and Model. Hidden intermediates cannot expose downstream Assets, context or counts. The current authenticated Asset and Source System metadata APIs have no per-record read ACL or lifecycle-state privacy filter. Accordingly, inactive sources and archived Assets remain catalogue-readable; metadata management permissions do not become read restrictions. This API does not invent additional privacy rules or expose connector settings. Anonymous readers cannot access logical/physical context through this endpoint.

Successful responses are complete relative to the authorized direct mappings and supported semantic levels. Optional namespace context is bounded to three containment hops. Empty results and request failures remain distinct. The service uses the existing request-scoped SQLAlchemy session without a commit or additional connection, following the application's MySQL read-transaction convention.

Limits match the existing Explorer: 200 nodes, 400 edges and 1,000 mapping rows per stage. Context is limited to 1,000 rows per containment hop. Representation, implementation and Asset reads use bulk queries; the service does not load complete logical models or issue one query per concept/Asset. A bound failure returns HTTP 422 with no partial graph:

```json
{
  "detail": {
    "code": "business_linkage_limit_exceeded",
    "message": "Business linkage exceeds the complete-result display limits.",
    "limits": {
      "nodes": 200,
      "edges": 400,
      "mapping_rows": 1000,
      "context_rows_per_hop": 1000
    }
  }
}
```

These errors disclose configured bounds only, without inaccessible IDs, names or totals. Query failures propagate as failures and are never replaced by a successful empty graph.

## Frontend adapter guidance

Generate TypeScript types from FastAPI's OpenAPI schema using the repository's existing client-generation scripts. Map each `nodes[].id` to the Vue Flow node ID, use `kind` for its custom card, and use `lane` to constrain it to Business, Logical or Physical during ELK layout. Parent context belongs in card metadata or the inspector.

Map each edge's stable ID, source and target directly to Vue Flow. Use its relationship and label for representation/implementation connections. These are semantic concept connections, so they need neither foreign-key cardinalities nor ERD Attribute-row handles. Keep the assertion provenance available for inspection. The browser measures cards and calculates all layout coordinates, bend points and viewport state; none are part of this API contract.
