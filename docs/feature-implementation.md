# Feature Implementation Reference

[Documentation index](README.md) · [Project overview](../README.md)

Developer notes on catalogue routes, Data Use Contract flows, generated API types and browser scenarios. For business workflows, start with the [marketplace guide](README.md).

## Domain Experiences

The application uses hash routing. The main **Domains** navigation opens `#domains`, a read-only discovery catalogue with real domain descriptions, persisted icons, name/description search, alphabetical sorting, and data-product counts. Cards open a minimal consumer detail at `#domains/:id`.

Administrators can open **Manage domains** in their profile menu to reach `#admin/domains`. This preserves the existing management table and nested Create/Edit forms and Delete actions. Other roles receive an access-denied message. The management listing uses the admin-only `GET /admin/domains` API; existing domain CRUD APIs are unchanged.

Domain type, status, business-term counts, and use-case counts are omitted because the current domain API does not provide them. Failed product-count requests omit counts rather than display misleading zeros.

## Requesting Data Use Contracts

The single-page request form is available at `#data-use-contracts/request`.
**Request access** on a Data Product supplies `?dataProductId=<id>`;
**Create Data Use Contract** on a Use Case supplies `?useCaseId=<id>`.
Preselected entities remain editable. Requests require exactly one Use Case,
one or more unique Data Products, purpose, justification, and a start date.
An optional end date cannot precede the start date.

The form posts to `POST /data-use-contracts`. On success it replaces the form
with saved details loaded from `GET /data-use-contracts/{id}` and replaces the
URL with `#data-use-contracts/request?contractId=<id>`. Refresh restores this
read-only view without posting again. Its section links open the canonical
`#data-use-contracts/<id>?section=<section>`
detail route, both immediately after submission and after refresh. Other detail
links use the same application navigation as contracts opened from the catalogue.
It displays the persisted requester and
submission time, Use Case, dates, purpose/justification, actual approval progress
and every requested product's domain, assigned approval owner and decision.
Long purpose/justification text can be expanded; the products table scrolls
within the page on narrow screens. Links lead to the Use Case, products,
My requests and marketplace. Owners decide approvals from **My tasks**.

Creation errors preserve the editable form for retry. If the subsequent detail
read fails, the confirmation retains the saved ID and offers a detail-only retry
and My requests, never another create request. An inaccessible restored ID shows
a read error, not a false successful submission. Regenerate the request/response TypeScript types from
the running FastAPI OpenAPI schema with
`cd client && npm run generate:data-use-contract-types`.
Regenerate the enriched detail types with
`cd client && npm run generate:data-use-contract-detail-types`.

## Data Use Contract Overviews

Administrators can open **Data Use Contracts** in their profile menu at
`#admin/data-use-contracts`. **My requests** opens `#requests` for every
authenticated user. Both use the same responsive overview component.
My requests scopes both rows and summary statistics to the authenticated
requester; URL parameters cannot select another requester.

The overview uses `GET /data-use-contracts` for server-side search, status,
Use Case and domain filtering, sorting and pagination (25 contracts per page).
Filters, sort and page are reflected in the hash URL and restored on browser
navigation. `GET /data-use-contracts/summary` supplies scope-wide statistics,
independent of table filters. Both calls send `requested_by_me=true` on My requests.
The UI labels API status `proposed` as **Pending** without changing its value.
Pending reviewers come from the stored responsible owners in the API response,
not from the current owner of a Data Product.

References remain plain text until a contract detail route exists. The
overview does not offer approval decisions or implementation actions.
Regenerate its TypeScript contracts from FastAPI OpenAPI with
`cd client && npm run generate:data-use-contract-overview-types`.

## Use Case Details

The existing `#use-cases/<id>` route shows the Use Case identity, description,
owner, domain, status, business objective and expected value. Its section
tabs switch the visible content without changing the entity route. Overview
shows the full summary; Data use contracts and Data products show only their
respective information, with the shared hero retained. Tabs support arrow keys,
Home and End, and preserve loaded table pages when switching. **Create Data Use Contract** retains the
existing preselection flow.

Both embedded tables load five records per page from the server. Contracts use
`GET /data-use-contracts?use_case_id=<id>`; distinct governed products use
`GET /use-cases/<id>/contract-data-products`. Counts and product usage reflect
only contracts the current user may read, not legacy direct discovery links.
Admins can open the filtered full DUC overview when there are more contracts;
other users can browse every readable contract with the embedded pagination.
Product names open their existing detail pages.

Related information shows existing readable Business Terms. Documents,
stakeholder/asset counts, unmodeled Use Case dates and an audit-style activity
timeline are deliberately omitted. The existing personal interaction feed is
not a Use Case/DUC lifecycle audit log.

Regenerate the detail read types with
`cd client && npm run generate:use-case-detail-types`.
The Playwright scenarios live in `client/e2e/use-case-details.spec.mjs`;
set `E2E_ARTIFACT_DIR` to save light/dark screenshots at 1440, 1024 and 390px.

## Data Product Contracts

The existing `#products/<id>` detail page includes a **Data use contracts** tab.
It loads readable contracts containing exactly that product through
`GET /data-use-contracts?data_product_id=<id>`, newest first, five per page.
Rows show the contract reference, linked Use Case, purpose, overall status,
requester, submission timestamp and start/end dates. Existing requester,
snapshotted-owner and admin visibility rules apply; no approval rights are added.
The tab loads on demand and supports loading, empty, retry and pagination states.

## My Tasks

**My tasks** replaces the top-navbar **My products** shortcut and opens
`#my-tasks`. My requests is unchanged, and My products remains in the profile
menu. My tasks is also available there on mobile, where header shortcuts are
hidden. The current queue contains only Data Use Contract approvals, one task per
pending product association assigned to the authenticated, snapshotted owner.
Implemented contracts are not actionable. No generic Task table is created.

The page reuses `/data-use-contracts/pending-reviews/me` for server-side search,
domain filtering, oldest/newest/needed-by sorting and five-task pagination.
Filters and pagination are reflected in the hash URL. The owner cannot be
selected through URL parameters. `/data-use-contracts/reviews/me/summary`
provides actionable pending counts and all-time approved/rejected counts.
No SLA, recent-period claim or ambiguous fourth metric is displayed.

Approve/Reject opens a native, keyboard-accessible confirmation dialog with the
exact product, Use Case, purpose and justification. Approval comments are
optional; rejection requires a nonblank reason. Successful decisions refresh the
queue and summary with live-region feedback. Decisions are owner-authorized,
atomic and pending-only: stale or repeated submissions return `409` rather than
overwriting a completed decision. DUC status aggregation stays in the backend.

Regenerate the OpenAPI-derived types with
`cd client && npm run generate:my-task-types`.
Run browser coverage with `cd client && npx playwright test e2e/my-tasks.spec.mjs`;
set `E2E_ARTIFACT_DIR` to capture light/dark layouts at 1440, 1024 and 390px.
The existing shell is retained rather than adding the design reference's sidebar;
unmodeled policy links, overflow actions and DUC detail links are omitted.

## AI-assisted Business Term creation

On a Glossary detail page, users with Business Term creation authority can open
**Add multiple terms (AI)**. The workflow submits plain source text to
`POST /glossaries/{glossary_id}/business-terms/ai-suggestions`; the server loads
the current Domain, Glossary and term context and uses the configured Generation
provider for structured suggestions. It includes every existing term (name and
definition) for Glossaries with 100 or fewer terms and includes none when there
are more than 100. At most 25 suggestions are returned.

Analysis does not create records. The user selects eligible proposals and submits
them to `POST /glossaries/{glossary_id}/business-terms/bulk`. The service checks
current normalized names while holding the Glossary row lock, creates selected
terms through the existing revision-aware creation service and commits all terms
atomically. Conflicts return `409` without partial creation. Successful creation
refreshes the current Glossary's Business Terms in place. Source text is limited
to 50,000 characters and is not logged by this workflow.
