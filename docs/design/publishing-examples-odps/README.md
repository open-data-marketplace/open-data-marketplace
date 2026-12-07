# Validated declaration examples

All four complete YAML documents validate against pinned ODPS 1.1.0 and the
local Marketplace profile v1. The unrelated example is **business-invalid** after
the first publication: standard conformance does not grant Asset membership.
Equivalent JSON is the parsed document without changing its field values.
Programmatic API/MCP publication declares Tables only. Physical Columns remain
part of complete inventory-backed schema evidence, not direct Product membership.
The `mysql://` identifiers describe external MySQL Assets; the application and
integration tests use PostgreSQL.

Catalog prerequisites: enabled owner `publisher.example`, Data Domain `Customer`
with example ID `1`, active table `mysql://example/customer/customers`, and explicit
`contains` edges to `customer_id` and `contact`. The identifier column has
`decimal(10,2)`, precision 10, scale 2, non-nullability; the contact column has
`varchar(100)` and nullable true. The table's primary key is known absent (`null`),
foreign keys, indexes and table/column constraints are known empty (`[]`) from
actual catalog evidence. These facts must be complete in the immutable 1.0.0
baseline to prove the later minor compatible; missing facts are reported as
incomplete evidence, never invented as empty constraints. Unknown historical
evidence blocks patch/minor compatibility and requires an explicit major baseline.

Supply the YAML string as `declaration` to the REST validation/publication
operation, or supply the equivalent JSON object. Use the authenticated enabled
owner with Data Domain publication authority. For publication set `confirmed: true`;
this confirmation and ODPS `status: active` do not bypass owner acknowledgement
or confer Marketplace certification.

| Document | Trusted operation fields outside the declaration |
| --- | --- |
| [Independent 1.0.0](independent-1.0.0.yaml) | No Product/family/predecessor target; creates a new family. |
| [Compatible 1.1.0](compatible-1.1.0.yaml) | `data_product_id`: returned 1.x Product ID; `expected_current_version: "1.0.0"`. Refines consumer documentation without changing the table-only membership. |
| [Major 2.0.0](major-2.0.0.yaml) | `family_id`: returned internal family ID; `predecessor_id`: returned 1.x Product ID. The example assumes Product `101`; replace this document assertion and the operation's predecessor together with the actual returned ID. |
| [Invalid unrelated 1.0.0](invalid-unrelated-1.0.0.yaml) | No existing target; returns HTTP 409 `ASSET_FAMILY_CONFLICT` at the mapped Qualified Name, without exposing the other family's Product IDs or names. |

Replace the example domain ID and catalog identifiers with exact existing
identities in your environment; never create missing Assets through a declaration.
For an email reference use standard `team.members[0].username` (ODPS defines it
as username **or email**) and `owner_reference_kind: email`; no heuristic fallback.
Previews are advisory and leave records/memberships unchanged. Publication
revalidates under the family/Product/Asset transaction boundary.

Optional `deployment_provenance` is retained as supplied, **unverified** provenance.
It cannot set the authenticated publisher, channel, creation method or ownership.
Additional standard `customProperties` vendor entries are preserved verbatim.
SQL, monitoring text and other extension contents are evidence only and are
never executed by publication.

The PostgreSQL regression loads these files, binds only actual fixture domain/owner and
predecessor IDs, publishes 1.0.0 → 1.1.0 → 2.0.0, proves both majors retain their
selected memberships and verifies the unrelated example fails without mutation.
Both majors use one unchanged physical table with all its physical Columns.
Neither declaration filters Columns or authorizes physical deletion. Known conflicting live
structure blocks publication; snapshots alone never prove runtime compatibility.
