# Initial ODCS generation — Task 3

Submitting a new Data Use Contract now captures one consolidated ODCS v3.2.0
document as immutable **Revision 1**, event `requested`, state `committed`.
The DUC remains Proposed with its existing pending per-product approval records.
The current pointer advances; effective and implemented pointers remain unset.
The portable extension includes its derived `effective_access` column allowlist
from Revision 1, so a later exclusion updates that list rather than introducing
the entire list for the first time. Existing immutable revisions are not rewritten;
their first policy update may still introduce this previously absent list.
Existing contracts without revisions remain readable and are not backfilled.
No approval, provisioning or frontend workflow is introduced.

| Responsibility | Implementation under `server/app/data_use_contracts/` |
| --- | --- |
| Initial document and Revision 1 | `generation.py` |
| Requested Product/Asset graph and effective levels | `requested_scope.py` |
| Canonical physical identifiers and deployment context | `physical_locations.py` |
| Reviewed source type mapping | `native_types.py` |
| Pinned official schemas | `odcs_validation.py`, `odcs/` |
| Typed portable extension and catalogue checks | `odcs_extension.py`, `semantic_validation.py` |
| Approved masking definitions | `masking_catalog.py`, `revision_runtime.py` |
| Atomic creation and retry receipts | `service.py`, existing `access_request_service.py` |

## Physical and canonical identity

`physical_locations.py` verifies the registered Source System against the exact
connector URI, then derives physical components from that URI. It never builds
locations from human display names. Column paths must resolve beneath the exact
source-qualified parent table reached through containment.

Asset native external IDs and qualified names have different uniqueness rules:
the ORM permits path reuse for records with distinct native IDs. Semantic
validation therefore rejects multiple available records claiming the same
source-qualified path. Historical missing/archived records do not make the one
current physical identity ambiguous.

For Unity Catalog, the qualified physical name is `catalog.schema.table`, such as
`prod.customer.customer_profile`. Components needing quoting retain explicit
boundaries. The extension also retains the full connector identifier, stable
Source System ID/code, source type and available environment/cloud/workspace/
metastore context. Recognized public Databricks workspace URLs can supply cloud
and workspace context; arbitrary homepages are not treated as workspace hosts.
Private connection settings and credentials are never decrypted or copied.
Unavailable optional context remains null. Stable Source System identity and its
frozen canonical URI distinguish otherwise identical three-part names across
registered workspaces and environments.

Databricks `servers` use official `type: databricks` with actual catalog/schema.
MySQL catalogue references use `type: custom`, with their actual source type in
the Marketplace extension: the catalogue may not publish a host/port, which the
official MySQL server definition requires. Generation does not fabricate those
values or publish private connection settings. Every Asset identity identifies
its exact `server_reference`; future provisioning resolves the registered Source
System rather than treating that label as a connection string.

Objects use stable Product/table IDs and unique context-qualified logical names.
Properties use stable column IDs. Original descriptions, physical types and
known required/nullability flags are preserved. Sorting uses stable identities
and server namespace keys, independently of query order.

## Official specification and tooling

Generation uses [ODCS v3.2.0](https://bitol-io.github.io/open-data-contract-standard/v3.2.0/),
not the older Data Contract Specification (`models`/`fields`). The
[official CLI documentation](https://cli.datacontract.com/open-data-contract-standard)
identifies v3.2.0 as current and supports retained v3.1 contracts.

The unmodified official JSON Schema is pinned at release commit
`f0bdad95346905d500be5ef4b2c2d9b1d95223b7`, SHA-256
`edb41f33ec46e84780e99872ab2bd67f074959d2bf3e9c9fc54e61f8982b0d93`.
Its upstream Apache 2.0 license is unchanged. The older v3.1.0 schema/pin is
retained for validation of existing revisions; generation always emits v3.2.0.
Validation receipts identify the version actually used.

Python tooling was inspected at [datacontract/datacontract-cli commit
`c7e98f706dda3d8856f93742b339674a333cc2a2`](https://github.com/datacontract/datacontract-cli/tree/c7e98f706dda3d8856f93742b339674a333cc2a2)
(manifest version 1.2.8):
`datacontract/data_contract.py`, `datacontract/lint/resolve.py` and its dependency
manifest. Its ODCS lint path selects a versioned JSON Schema and uses Python
`jsonschema`; it also uses the `open-data-contract-standard` model package.
Marketplace uses its already installed JSON Schema engine directly against the
unmodified official schema, retaining strict unknown-field checks. No CLI or
model package was installed, and no dependency was upgraded. This is official
schema validation, not a claim that the CLI's source-data tests were run.

## Namespaced policy extension

ODCS v3.2 permits `customProperties` arrays containing `property`, `value`, optional
`vendor`, `description` and `id`. The generator uses the exact official syntax:

```json
{
  "customProperties": [{
    "vendor": "marketplace",
    "property": "contractScope",
    "value": {
      "extension_version": 1,
      "data_use_contract_id": 123,
      "data_product_ids": [7],
      "policies": {
        "target": "source_system",
        "columns": [{
          "data_product_id": 7,
          "table_asset_id": 10,
          "column_asset_id": 11,
          "action": "include",
          "reason": "Requested by the consumer"
        }],
        "row_filters": [],
        "product_conditions": [],
        "shared_conditions": []
      },
      "filter_previews": []
    }
  }]
}
```

This excerpt omits optional null masking fields; it is not a complete ODCS
document. `assetIdentity` custom properties on every object/property carry the
Product, table, optional column, effective classification and typed physical
location. No nonstandard root fields are introduced.

Every bound column has an explicit Include/Exclude/Mask decision. Revision 1
contains Include for every requested column and no masks or row filters. The
portable extension and persisted typed policies must agree semantically;
parameter defaults are normalized into both after validation. Product policies
are compared through their typed scopes, so duplicating them in the portable
root extension does not turn one owner's change into an edit of shared terms.

Mask decisions require an approved server-side ID/version, validated parameters
and the registered output type. The minimal registry contains `redact` version
`1`, output `string`, with an optional bounded `replacement` string defaulting to
`[REDACTED]`. No owner supplies an implementation or SQL template. Extending the
registry requires a reviewed parameter schema, output contract, implementation
design for the future target and tests. Redaction is not an anonymity guarantee;
content fingerprints are not privacy transformations.

Row filters attach to tables/views and contain the allowlisted predicate AST,
stable referenced column IDs, named parameter values and reason. A filter may
reference a column whose output action is Exclude, provided that column remains
in the requested schema. Preview text and bound parameters come from backend
validation. Altering the supplied preview independently is rejected. The
MySQL/Databricks profiles support the existing comparisons, membership, null
checks and boolean groups; future execution must compile the AST for the resolved
Source System. It must not execute the display string.
Other standard ODCS descriptive transformation fields and unknown vendor
properties are not trusted access-policy implementations either.

Extension version 1 combines separate filters for one table with **AND**;
OR exists only inside an explicit predicate group. Named input parameters belong
to their filter UUID. A future compiler must allocate unique target parameter
slots across the combined expression. Output is exactly the Include/Mask
projection; zero projected columns means no output, never implicit wildcard
access. A mask's registered output type describes the projected value while the
original ODCS property retains the discovered source type.

Future provisioning must select the effective approved revision, validate its
owner decisions/fingerprints, resolve each stable Source System/table identity,
apply projection and approved masks, and compile structured table filters.
Current evidence and a submitted Revision 1 are not approval or deployed access.
Original requested schema is always recoverable from Revision 1.

## Transactions and retry behavior

Submission validates the existing DUC and caller, locks participating Product
ownership, stages the DUC and copied approval assignments, resolves complete
technical scope, builds ODCS, then validates official syntax, classifications,
locations, membership and policy extensions. Only then does it append Revision 1
and set `current_revision_id`. Any failure rolls back the submission. No ORM
schema change or new Alembic migration is needed for Task 3.

Creation and reviewed-submission OpenAPI responses document the shared typed
error model. Official/semantic failures use `detail` entries with `layer`,
`code`, `path` and `message` (for example `PHYSICAL_LOCATION` at `assets/10`).
Transport validation retains FastAPI's location/message form. Missing types,
unsupported locations and invalid policy metadata return 422; reused keys with
different intent return 409. Errors do not echo source credentials or SQL.

The reviewed request path retains its existing required UUID and row lock.
Direct `POST /data-use-contracts` additionally accepts optional
`Idempotency-Key: <UUID>`. Reusing that caller-owned key with the same body
returns the original contract; a different body returns 409. A locking read of
the receipt and contract avoids stale MySQL snapshot visibility during a race.
Calls without a direct key preserve existing creation semantics; clients needing
retry safety must retain and resend a key. Intentional new keys may create new
requests with identical business information.

## Example, tests and upgrades

[The complete generated JSON example](design/publishing-examples-odcs/duc-odcs-v3.2.0.json) comes from
the real-MySQL representative test fixture: two Products, two approval owners,
five tables/views, forty columns, two Source Systems, multiple catalogs, repeated
table names and Confidential/Internal classifications. All identities are
synthetic test data. It passes the real pinned official-schema validator and
Marketplace semantic checks before persistence. Stored JSON/YAML safe round trips are
also tested; no YAML execution or arbitrary SQL is involved.

`tests/data_use_contracts/test_duc_generation_mysql.py` covers generation, binding and identity
validation, types/nullability, inheritance, cross-environment collisions, nested
containment, column-only mappings, history, rollback, HTTP retry keys and policy
security. Existing revision and DUC suites remain regression coverage.

Committed multi-session submission tests retain immutable evidence in a dedicated
database ending in `_duc_submission_test`; ordinary tests use outer rollback
transactions. Do not delete history just to clean a shared test fixture. With
that dedicated database already migrated, run from `server/`:

```bash
RUN_DUC_SUBMISSION_TESTS=1 uv run pytest -q tests/data_use_contracts/test_access_requests_mysql.py tests/agent/test_agent_access_requests_mysql.py
```

To upgrade the standard: inspect the stable release and Python tooling; vendor
the exact schema/license with commit and digest; retain historical pins; review
standard field/custom-property changes; update version literals, generator and
version-gated semantic validation together; validate representative JSON/YAML,
negative cases and legacy revisions; rerun backend checks. Do not reserialize or
rewrite immutable documents to upgrade them. Schema or extension changes that
alter persisted ORM structures require their own reviewed additive migration.

## Owner review after generation

Task 4 now activates [revisioned owner review](data-use-contract-owner-workflow.md)
after the initial capture. Requested Revision 1 remains unchanged. Each committed
owner addendum and approval validates a complete new snapshot; final approval
moves the effective pointer without moving implemented access. Provisioning
remains outside this implementation.

## Stored artifacts and Product-family compatibility

Migration `0105_duc_stored_yaml` adds immutable `odcs_yaml` text beside each revision's JSON. Initial submission, owner addendums, drafts, decisions and amendments serialize once within the same transaction. The actual final document is schema-validated after assigning its server-owned version/status, then hashed and stored atomically. Rejected validation leaves no partial revision or approval.

Every new document uses its immutable revision number as `version` (the string `"1"`, `"2"`, etc.). Pending committed review is `proposed`, saved drafts are `draft`, rejection is `rejected`, and a final approved revision is `active`; `apiVersion` still identifies the pinned ODCS standard. Historical JSON metadata is not rewritten during backfill. These labels do not grant or provision data access.

Physical Asset reuse across same-family Product entries is supported for requests selecting either sibling or both. Each selected Product has its own ODCS object, bindings, policies, copied approval owner and fingerprint even when the physical Asset ID and Qualified Name are shared. An owner cannot change another selected Product's projection. Global physical-identity ambiguity and unrelated-family accountability remain validation failures.
