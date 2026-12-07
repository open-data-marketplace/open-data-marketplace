# Critical Data Elements backend

## Existing architecture and decisions

Marketplace uses capability folders under `server/app/`, SQLAlchemy integer
identities for Business Terms, Domains and Users, shared UTC-naive MySQL DATETIME
columns, Pydantic v2 contracts and authenticated routers with shared `/api` aliases.
A Business Term is a stable identity with immutable content revisions. A CDE
references that identity and reads its current name; it stores no copied definition.
No applicable ADR or existing dedicated Data Quality requirement/check models were
found. The domain glossary now defines Critical Data Element explicitly.

`app/critical_data_elements/` follows the existing model/schema/repository/service/
router separation. Model registration happens before router modules construct ORM
loaders, avoiding partially configured relationships on startup. No Vue code,
generated client, demo seed, pre-existing data or unrelated domain model is changed.
The Business Term gains only its requested designation relationship.

## Scope, integrity and retention

A domain designation has a required existing Domain reference; enterprise scope
uses NULL. These are independent records: an enterprise designation neither replaces
nor propagates into domain designations. Any readable Term may be designated in
more than one domain; authority is evaluated against the designation's domain,
while Term read visibility is checked independently.

Migration `0069_critical_data_elements`, after `0068_shared_comments`, creates only
`critical_data_elements`. Its stored generated INTEGER `scope_key` is
`coalesce(data_domain_id, 0)`. The unique index on `(business_term_id, scope_key)`
therefore treats enterprise scope as zero. A check excludes zero/negative domain
references; actual domains have foreign-key integrity. Status is excluded from
this unique key, so retirement never frees the designation's identity or scope.
Duplicate races are enforced by MySQL, not merely a pre-insert lookup.

Foreign keys to Term, Domain and Users use RESTRICT to preserve governance
attribution. Optional Owner/Steward metadata must reference enabled users at write
time; this metadata does not confer permissions. No User details beyond IDs are
returned. Term and Domain summaries contain only IDs and current names.

Database checks require non-blank bounded justification, positive row versions,
paired approval fields, approval metadata for APPROVED status, no approval on a
PROPOSED designation, and retirement attribution for RETIRED status. The ORM also
rejects scope/Term/creation-identity changes and ordinary physical deletion.
No DELETE endpoint exists. Retention or permanent erasure needs a separately
reviewed workflow; it is not implemented here.

Timestamp persistence follows Base's existing UTC-naive DATETIME convention;
responses explicitly attach UTC and serialize with `Z`. UTC is obtained using
`datetime.now(UTC)`, never local wall time. This avoids changing shared timestamp
infrastructure. Retired-by/at are additional lifecycle columns needed to attribute
retirement. Both timestamps required by Base remain the final table columns.

## Authorization and lifecycle

All endpoints use CurrentUser and DatabaseSession. Services independently check
that the actor is an enabled User. Term visibility reuses
`glossaries.repository.restrict_to_visible`, including private-glossary access.
It runs before pagination/counting and on direct/nested relationship reads.
Private and missing records both return 404; catalogue reads do not gain authority
from the designation creator or named CDE Owner/Steward.

| Action | Enterprise | Domain |
| --- | --- | --- |
| Read | Enabled reader with Term visibility | Enabled reader with Term visibility |
| Create/update | Administrator | Administrator or exact-domain Owner, Lead Steward, Steward |
| Approve | Administrator | Administrator or exact-domain Owner/Lead Steward |
| Retire | Administrator | Administrator or exact-domain Owner/Lead Steward |
| Reactivate to proposal | Administrator | Administrator or exact-domain Owner, Lead Steward, Steward |

Domain decisions reuse `policy.has_domain_responsibility` and the existing
`GOVERNANCE_ROLES`/`PUBLICATION_ROLES`, rather than adding a parallel CDE RBAC system.
Approval and retirement are formal governance decisions, analogous to publishing
or archiving a Business Term. Domain hierarchy does not inherit these permissions.
No new approval permission or role assignments are needed. Asset Custodian grants
and accountability metadata do not authorize CDE writes.

Allowed lifecycle transitions are PROPOSED → APPROVED, PROPOSED → RETIRED,
APPROVED → RETIRED, and RETIRED → PROPOSED. Creation always proposes. Approval
records the actual actor and UTC timestamp. Retirement preserves earlier approval
metadata where applicable. Reactivation clears approval and retirement metadata;
it requires a fresh approval, while existing audit receipts retain prior decisions.
Approved records may receive authorized editable-metadata changes; this iteration
adds no revision or automatic reapproval workflow for those edits. Retired records
must be reactivated before metadata edits.

PATCH cannot accept status, scope, Term, creator, timestamps, approval fields or
row_version. Lifecycle operations have dedicated endpoints. Every mutation after
creation requires If-Match, using the shared parser/checker: 428 means missing token,
400 malformed token, and 412 stale token. Row locks and SQLAlchemy's version
predicate prevent lost updates, including stale ORM writes. Invalid transitions and
duplicate/FK races return 409; schemas reject invalid values with 422. Writes and
existing audit receipts commit or roll back together. Audit stores actors, changed
field names and safe numeric references, not justification/impact content.

## API and examples

Routes are available both unprefixed and under the standard `/api` alias:

- GET/POST `/api/critical-data-elements`
- GET/PATCH `/api/critical-data-elements/{id}`
- POST `/api/critical-data-elements/{id}/approve`
- POST `/api/critical-data-elements/{id}/retire`
- POST `/api/critical-data-elements/{id}/reactivate`
- GET `/api/business-terms/{id}/critical-data-elements`

Listing returns `items`, `total`, `offset`, `limit`; default size is 25, maximum 100.
Order is most recently updated, then ID descending. It supports `business_term_id`,
`data_domain_id`, `enterprise_only`, `criticality`, `status`, `owner_id`, `steward_id`,
`review_date` (exact), `review_date_from` and `review_date_to` (inclusive).
`enterprise_only=true` explicitly selects SQL NULL; false selects domain scopes;
omission selects both. Do not send the string `null` as a domain ID. Contradictory
enterprise/domain filters or reversed date ranges return 422. The Term relationship
endpoint is paginated too. Eager Term/Domain summaries keep query count bounded.

With an authenticated administrator cookie, create an enterprise designation using
an actual readable Term ID:

```http
POST /api/critical-data-elements
Content-Type: application/json

{
  "business_term_id": 12,
  "data_domain_id": null,
  "criticality": "CRITICAL",
  "justification": "Inaccurate values would compromise regulatory reporting.",
  "business_impact": "Late or incorrect reporting and remediation effort.",
  "review_date": "2027-01-15"
}
```

An administrator or authorized domain Steward can create a domain designation:

```http
POST /api/critical-data-elements
Content-Type: application/json

{
  "business_term_id": 12,
  "data_domain_id": 3,
  "criticality": "HIGH",
  "justification": "Customer decisions depend on a reliable interpretation.",
  "owner_id": 7,
  "steward_id": 9
}
```

IDs above are illustrative, not seed identities. These writes return 201, a
PROPOSED representation and `ETag: "1"`. An authorized decision-maker then uses:

```http
POST /api/critical-data-elements/42/approve
If-Match: "1"
```

## Future integration boundary

There is no direct Term-to-Asset mapping in the existing model. The read-only
`service.related_physical_assets` follows existing published
DataProductBusinessTerm → DataProduct → DataProductAsset associations, excludes
retired/unpublished Products and archived Assets, deduplicates and paginates.
It authorizes the CDE/Term first. These are indirect associations, not proof that
an Asset implements the Term, and no designation is propagated to those Assets.
No extra mapping table or endpoint is introduced for this lookup.

The original CDE foundation did not implement downstream governance integrations.
Confidentiality classification is now supported separately: a classification on
the CDE can reach Assets through the published association above. It does not
propagate the CDE designation or its criticality, or classify the intermediary
Term/Product. See [Confidentiality Classifications](classifications.md) for the
current inheritance contract. Data Quality requirements/checks, policies and
enterprise designation inheritance remain separate future capabilities.
