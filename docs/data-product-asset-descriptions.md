# Asset descriptions during programmatic publication

Programmatic Data Product publication can optionally update the descriptions of explicitly mapped catalog **tables**. Other explicit Asset kinds are currently rejected by the programmatic publication API; the steward UI retains its existing selection contract. The stored field is **`Asset.description`**, a nullable text field. The Asset editor calls it **Definition**; this is the same field. A Product's own `description.purpose` maps to its Product definition and never updates an Asset.

This behavior is shared by REST, MCP and native-assistant programmatic publication. It does not change the pinned official ODPS 1.1.0 schema, provision underlying data access, or create missing Assets.

## Accepted location and presence semantics

ODPS 1.1.0 does not define Marketplace's physical schema mappings. Use the existing vendor extension under `outputPorts[].customProperties[]`, where both `property` and `vendor` are `marketplace`, then `value.elements[].description`. Explicit input-port mappings use the same profile and independent permission rules. The mapping field is **`qualified_name`**, not `qualifiedName`. The profile remains `marketplace-publishing-v1`, with an additional optional nullable description field; the vendored profile schema and its integrity digest are updated together.

```yaml
outputPorts:
  - name: applications
    customProperties:
      - property: marketplace
        vendor: marketplace
        value:
          profile: marketplace-publishing-v1
          elements:
            - logical_name: application_register
              kind: table
              qualified_name: dap_catalog://example/application_register
              description: Application records for approved analytical use.
```

| Mapping field | Catalog operation |
| --- | --- |
| No `description` key | Preserve the existing value, including an existing null or empty string. |
| `description: Useful text` | Set that exact nonblank text. Leading/trailing spaces in nonblank text are retained. |
| `description: null` | Clear to the catalog's SQL `NULL` empty representation. |
| Bare `description:` | YAML null; clear. |
| `description: ""` or a whitespace-only string | Clear to SQL `NULL`. |
| `description: "null"` | Set the literal text `null`. |

Use [the complete editable ODPS example](design/publishing-examples-odcs/publish-asset-descriptions.yaml) with the [real publication walkthrough](try-programmatic-publication.md). Replace the UUID, owner, Data Domain and Qualified Name with authorized disposable catalog records before submitting it. This example sets a table description; replace that field with `description: null` to explicitly clear the table description.

The extension's field permits strings or null, and rejects numbers, booleans, arrays and objects. Nonblank text is checked against MySQL `TEXT` capacity before writes (65,535 UTF-8 bytes); the existing declaration size/depth/node limits also apply. Standard ODPS output-port `description` remains a non-nullable string and is only port documentation. Do not put a null there or add unsupported top-level schema fields. The official validator runs before Marketplace profile interpretation.

Only the table uniquely resolved by an exact, case-sensitive Qualified Name is affected. Display names and optional `logical_name` labels never identify write targets. Setting a table description does not update its columns. Assets absent from the declaration remain unchanged. An ambiguous/nonexistent Qualified Name cannot authorize a write.

## Authorization and transaction behavior

Publication permission and Asset metadata permission are independent. Administrators, or human Data Engineers/Data Custodians with the existing Application Domain-and-descendant scope, can request updates when they also hold the required Data Product publication authority. Source-less Assets and Sources without an Application Domain remain outside responsibility-derived metadata grants. Product ownership, publication authority and same-family Asset sharing grant no additional metadata rights.

External applications can separately receive the dedicated
[Asset description PATCH permission](application-asset-discovery.md#update-descriptions-and-data-ownership),
but that grant does not authorize description intents through publication.
External agents also have no Asset metadata grant through this publication path.
Both may publish declarations with omitted Asset descriptions, while a requested
publication set/clear is rejected with HTTP 403 and structured
`ASSET_DESCRIPTION_AUTHORIZATION`, including the mapped field path. An
administrator's browser session or credential-issuer identity does not supply
missing machine permissions. Use the dedicated Asset API for authorized
application edits, or a human publisher with independently authorized metadata rights.

A requested no-op set/clear still requires metadata permission. Omission never requires that extra permission merely because a catalog value exists.

`POST /data-product-publications/validate` resolves all mappings, checks rights and returns the intended values in `proposed_schema_snapshot`. Actual requested changes also appear in `metadata_changes` with `ASSET_DESCRIPTION_CHANGED`, `category: metadata` and `scope: catalog_evidence`. Validation never stages Asset edits. Its `expected_revision` binds both the proposed result and the current before-values of requested edits; revalidate if those values change.

`POST /data-product-publications` reruns validation under the existing locks, stages Asset updates and stores the declaration, resulting snapshot, release, audit receipts and existing publication indexing work in one transaction. A reference, authorization, compatibility, persistence or indexing-queue failure rolls everything back. An existing published release remains intact. No post-publication callback writes descriptions.

Only real stored-value changes dirty an Asset or create an Asset-change audit receipt. Ordinary audit receipts retain their existing content-minimizing policy: they identify the authenticated actor, Asset and changed field names. The immutable release's `validation_report.asset_description_changes` retains `asset_id`, declaration field path, `before` and `after`; its release ID/version and typed actor snapshot supply publication context. There is no duplicate catalog field or parallel Asset history table.

Catalog Asset search reads `Asset.description` directly from committed SQL state. Assets have no separate semantic-index representation or description cache to refresh. The existing Product semantic-index outbox operation remains in the publication transaction; workers cannot observe uncommitted changes. No unsupported Asset index jobs are invented.

## Ownership proposals and UI-generated declarations

When `POST /data-product-publication-drafts` stages ownership acknowledgement, explicit intents and the exact original YAML are retained in the Product's pending `publication_proposal` JSON column. It does **not** update descriptions or create a formal release. Complete the normal human ownership task, then resubmit the declaration through validation/publication with the returned Product ID. Current metadata permissions, references, before-values and version rules are rechecked then. Revoked metadata authority rejects publication and preserves the pending proposal. Successful publication clears it atomically.

A pending proposal with explicit metadata intent cannot be published through the UI generator, which returns an actionable `PUBLICATION_PROPOSAL_REQUIRES_API` conflict. This preserves the distinction between the submitted command and UI-generated evidence. Ordinary UI publication remains snapshot-only: copied descriptions from prior programmatic declarations are stripped from fresh generated mappings, and generated snapshot descriptions never become catalog-write intents. Existing successful release retries retain their original immutable evidence.

Migration `0103_publication_descriptions` adds this nullable JSON column after `0102_data_engineer`; existing Products get SQL null and existing releases are unchanged. Its downgrade refuses while pending proposals exist, so complete publication or explicitly remove those pending Products before downgrading. It never discards pending input silently.

## Versions, sharing and retries

Description-only changes are metadata and are permitted under the existing patch policy. Physical types, nullability, keys, mappings, membership, containment and all other compatibility checks remain authoritative. Input descriptions are excluded from structural upstream-mapping comparison, while every other upstream mapping field keeps its original comparison behavior. Historical snapshots without description evidence are not treated as proof of a null description or as automatic drift.

The catalog description is shared across Products that reference the Asset. Updating it does not publish sibling Products, change their current versions or rewrite historical YAML/snapshots. The new release captures intended resulting descriptions, including retained catalog values for omitted fields, without injecting them into the original submitted document.

Normalized declaration hashing retains key presence: omitted and explicit null/blank are different requests. Original submitted YAML, including comments and line endings, stays exact. An identical authorized retry returns the existing immutable release **before** applying intents, creates no duplicate Asset or release audit records, and cannot overwrite a later catalog edit. A new release may intentionally reapply a description. Existing receipt authorization still applies; a replay is not a new metadata write grant.
