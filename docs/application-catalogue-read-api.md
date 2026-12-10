# Application catalogue reads and responsibility lookup

External applications authenticate with their own bearer token. Every request
rechecks the enabled registration, current credential, selected permission and
exact assigned Data Domain. Human sessions and agent tokens do not substitute
for application credentials. Existing `/application` routes remain compatible.

Enable these independently in Settings → External apps:

| Permission | Reads |
| --- | --- |
| `asset_read` | [Assets](application-asset-discovery.md), including description search and type filters. |
| `data_product_get` | [Data Products](application-data-product-api.md), including name/description search. |
| `glossary_read` | Public Glossaries and published Business Terms. |
| `domain_responsibility_read` | Domain responsibility roster: User IDs, display names and roles. |

The last two permissions are new and start disabled for existing and new
applications. These reads grant no creation, update, ownership assignment or
publication authority. Product publication continues through its existing APIs.

## Glossaries and Business Terms

| Method and path | Result |
| --- | --- |
| `GET /application/glossaries` | Search public Glossary names and descriptions. |
| `GET /application/glossaries/{glossary_id}` | Read one public Glossary. |
| `GET /application/business-terms` | Search published Business Term names and definitions. Optional `glossary_id` narrows the results. |
| `GET /application/business-terms/{term_id}` | Read one canonical published Business Term. |

All list endpoints accept `search` (up to 255 characters), `offset` (default 0,
nonnegative) and `limit` (default 50, range 1–100). Search is a literal,
case- and accent-insensitive substring with surrounding whitespace trimmed;
`%` and `_` are ordinary characters. Blank search lists all readable records.
Results use stable ID ordering. The response has `domain_id`, `items`, `total`,
`offset` and `limit`, with totals calculated after scope and search filtering.

Only public Glossaries in the token's exact Data Domain are included; Collections
are excluded. A parent Glossary ID is returned only when that parent is also
readable. Terms must belong to a readable public Glossary, be current and
unarchived, and have a published revision. Draft-only Terms are excluded. When a
published Term also has a working revision, reads and searches use its published
name and definition. Referenced Terms must also satisfy the existing source
Glossary visibility rules.

Private, foreign-domain and missing detail IDs all return 404. A foreign or
missing `glossary_id` filter returns an empty page. There is no selectable
`domain_id`; scope comes from the token. These endpoints return
`Cache-Control: no-store`.

## Glossary authoring and draft Term creation

Two additional grants start disabled for existing and new registrations. Both
require `glossary_read` and are selected separately in Settings → External apps:

| Permission | Operations |
| --- | --- |
| `glossary_write` | Create public Glossaries and edit their names/descriptions. |
| `business_term_create_draft` | Create a first draft Business Term in a readable public Glossary. |

| Method and path | Request and result |
| --- | --- |
| `POST /application/glossaries` | Require `name`, `description` and `glossary_owner_id`. Returns 201 with the ordinary public Glossary projection. |
| `PUT /application/glossaries/{glossary_id}` | Require both `name` and `description`; replaces that metadata projection and returns 200. Other Glossary fields are preserved. |
| `POST /application/business-terms` | Require `glossary_id`, `name`, `definition` and `business_term_owner_id`. Optional `properties` and `status: "draft"`. Returns 201 with the draft creation receipt. |

The token determines the exact domain. New Glossaries are public, top-level
Glossaries with cross-Glossary relationship settings disabled. There is no
Glossary draft lifecycle in the current model: public Glossary visibility is
distinct from Term publication. These operations do not transfer ownership,
change privacy or hierarchy, move records between domains, create Collections
or author Business Objects/Attributes. Unsupported fields are rejected.

Names use the existing 1–255 character validation. Descriptions and definitions
may be empty, consistent with the ordinary editor. Term definitions must fit
65,535 UTF-8 bytes. `properties` uses the ordinary Term property schema: at most
100 properties, trimmed nonblank names up to 255 characters and values up to
10,000 characters. These APIs do not infer identity or uniqueness from names.

Owners must reference existing human Users. They are accountable owners, not
the credential issuer or the application's audit identity. Existing owner
reference rules do not require a domain role or an enabled account. Draft
revisions record `creator_application_id`; `created_by_id` is null. No publisher
or publication timestamp is set, and no published revision is created.

The Term receipt includes the new `id`, `glossary_id`, `domain_id`, name,
definition, owner ID, `status: "draft"`, `version: 1`, `working_revision_id`,
`creator_application_id` and properties. Existing application Term list/detail
endpoints remain **published-only**: a newly created draft will not appear there.
Human reviewers use the normal Marketplace workflow to review and publish it.
Draft status does not make content in a public Glossary private from authorized
human catalogue readers.

Missing, private, foreign-domain and Collection targets return 404. Missing
owners return 422, as in the domain services. Invalid bodies, publication
requests or unsupported fields return 422; missing current grants return 403.
The current credential and grants are locked and rechecked for every write.
Global and domain contribution pauses also return 403 with
`DOMAIN_CONTRIBUTION_DISABLED`; read access remains unchanged.

Glossary changes use the shared indexing/commit path. Term creation uses the
ordinary stable identity and immutable first-draft constructor. Audit records
attribute the application without impersonating the human owner. Persistence
conflicts return 409, and failed revision/indexing work rolls back the entire
write. Responses use `Cache-Control: no-store`. Creation is not idempotent:
repeating a successful POST can create another identity, so retain returned IDs
and reconcile uncertain results before retrying.

```bash
curl --request POST "$BASE_URL/application/glossaries" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"name":"Account vocabulary","description":"Shared account definitions.","glossary_owner_id":456}'

curl --request PUT "$BASE_URL/application/glossaries/123" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"name":"Account vocabulary","description":"Updated account definitions."}'

curl --request POST "$BASE_URL/application/business-terms" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"glossary_id":123,"name":"Account","definition":"A business account.","business_term_owner_id":456}'
```

Replace the example IDs with an authorized Glossary ID and existing User IDs.

## Term editing and publication

These independent permissions start disabled for existing and new registrations:

| Permission | Supporting grants | Operations |
| --- | --- | --- |
| `business_term_read_draft` | `glossary_read` | Read the current Term draft, or its published baseline when there is no draft. |
| `business_term_write` | `glossary_read`, `business_term_read_draft` | Edit name, definition, descriptive properties and optional change reason. |
| `glossary_publish` | `glossary_read`, `business_term_read_draft` | Publish an exact current Term content draft. Editing is not required for publication authority. |

| Method and path | Behavior |
| --- | --- |
| `GET /application/business-terms/{term_id}/working` | Return the selected content, `revision_id`, working/published pointers and `row_version`, with its `ETag` header. |
| `PUT /application/business-terms/{term_id}/working` | Save an immutable content draft using the current `If-Match` header. Returns the updated workspace and ETag. |
| `POST /application/business-terms/{term_id}/working/publish` | Accept `{"revision_id":123}` and the current `If-Match` header. Publish only that exact current draft and return the published workspace and new ETag. |

The explicit application publication permission is sufficient authorization;
there is no separate human approval stage. Creating or editing a draft does not
publish it. Existing human publication rules remain unchanged. Glossaries have
public/private visibility rather than a publication lifecycle, so publication
here concerns their native Business Term content.

All three endpoints are limited to current, unarchived, native Business Terms
in ordinary public Glossaries in the application's exact Data Domain. Missing,
foreign, private, Collection and imported targets return 404. Archived Terms or
drafts of an unsupported concept kind return 409. Normal Term list/detail and
search endpoints remain published-only; integrations retain a known Term ID
from creation or obtain it through published discovery.

PUT replaces the content projection: `name` and `definition` are required;
`properties` defaults to an empty list, and `change_reason` is optional (up to
500 characters). Existing name, definition-byte and property validations apply.
Ownership, parent, kind, Glossary and status fields are rejected with 422.
Editing a published Term preserves its served definition until publication;
superseded revisions remain immutable.
Saving identical content reuses the current draft or published baseline instead
of allocating another content revision.

Read the workspace and preserve its quoted ETag as `ETAG`. Both writes
return 428 without `If-Match`, 400 for malformed syntax, and 412 for a stale
version. A wrong or no-longer-current revision ID returns 409. Concurrent human
and application authors use the same locks and row-version rules. After an
uncertain write response, read the workspace and reconcile its revision IDs
before retrying with a new ETag.

Term revisions may include relationship and Data Product-link proposals from
other workflows. Application publication returns 409 while any such additions
or retirements are pending; it does not activate or discard them. Use the human
publication workflow for these combined packages. Existing published links
remain unchanged.

Live credentials, current grants and contribution availability are checked
before every mutation. Revoked or disabled credentials return 401; missing
grants and contribution pauses return 403. Successful writes attribute the
application without impersonating the human owner. Publication pointers,
immutable history, indexing and audit work commit atomically. Responses use
`Cache-Control: no-store`.

```bash
# Save the ETag returned here as ETAG, including its quotes.
curl -i "$BASE_URL/application/business-terms/123/working" \
  -H "Authorization: Bearer $APPLICATION_TOKEN"

curl -X PUT "$BASE_URL/application/business-terms/123/working" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H "If-Match: $ETAG" -H 'Content-Type: application/json' \
  --data '{"name":"Account","definition":"A business account.","properties":[],"change_reason":"Clarify definition"}'

# Use the new ETag and working revision_id returned by the edit above.
curl -X POST "$BASE_URL/application/business-terms/123/working/publish" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H "If-Match: $ETAG" -H 'Content-Type: application/json' \
  --data '{"revision_id":456}'
```

## Domain responsibility roster

`GET /application/domain/responsibilities` accepts the same search and pagination
parameters. `search` matches the preferred display name or first/last name. Optional `role` accepts these
existing canonical responsibility codes:

| Role | Meaning |
| --- | --- |
| `data_domain_owner` | Data Domain Owner, including the domain's recorded functional owner. |
| `lead_data_steward` | Lead Data Steward in this domain. |
| `steward` | Steward in this domain. |

Each person appears once, with `user_id`, `display_name` and a `roles` array.
OpenAPI names this projection `ApplicationDomainResponsibilityPerson`; it is
separate from the Application Domain custodian projection.
When filtering by one role, that person's other roles in the same domain remain
in the response. IDs are **User IDs**, not responsibility assignment IDs.
Display names prefer the identity-provider display name, falling back to first
and last name and then username when necessary.
Emails and account-management fields are omitted.

This is the recorded responsibility roster, including roleholders whose account
is currently disabled. It is not a list of eligible ownership candidates.
Data Domain ownership is distinct from Asset Data Ownership and Data Product
Ownership; their existing assignment and acceptance policies remain authoritative.

## Request examples

Use the configured API base URL (`http://localhost:8000` in local development)
and a separately granted application token:

```bash
curl --get "$BASE_URL/application/glossaries" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'search=Finance' --data-urlencode 'limit=20'

curl --get "$BASE_URL/application/assets" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'asset_types=database' --data-urlencode 'asset_types=schema'

curl --get "$BASE_URL/application/domain/responsibilities" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  --data-urlencode 'role=lead_data_steward'
```

Missing, invalid or revoked credentials return 401; missing selected permission
returns 403. Invalid filters or pagination return 422. FastAPI's `/openapi.json`
and `/docs` are the authoritative schemas. The Developer portal includes these
operations, permission requirements and generated request/response examples.
