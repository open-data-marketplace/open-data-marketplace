# Data Use Contracts

[Marketplace guide](README.md) → Data Use Contracts

A Data Use Contract (DUC) governs the use of one or more [Data Products](data-products.md) by exactly one [Use Case](use-cases.md). It records the intended purpose, business justification, requested period, requester and each product owner's decision.

Use a contract to make the intended use explicit and reviewable. Discovering a product, linking it to a scenario or seeing that it is Certified does not replace approval for that use.

For dedicated page walkthroughs, see [My Requests](my-requests.md) and [My Tasks](my-tasks.md). [From Discovery to Governed Use](governed-data-use.md) connects this workflow with discovery and practical source access.

## Submit a request

You can begin in three places:

- Select **Request access** on a Data Product to preselect that product.
- Select **Create Data Use Contract** on a Use Case to preselect that scenario.
- Select **Request new contract** from the contract overview or My requests.

Preselected choices remain editable before submission.

![Data Use Contract request form showing Use Case selection, Data Products, purpose, justification and dates.](screenshots/request-data-use-contract.png)

_Screenshot of the live request form with an existing Use Case preselected and no Data Product selected yet. The request has not been submitted._

1. Select exactly one existing **Use Case**. Type in **Search use cases** to show
   matching choices directly underneath the search field, then select a result.
   For example, `appl` finds **Application Portfolio Optimisation** when that Use Case
   exists in the catalogue. Clear the search to browse the Use case dropdown instead.
2. Choose one or more distinct **Data Products**. Search by product name or definition, and use the domain filter to narrow the results.
3. Enter the **Purpose**: what you intend to do with the data.
4. Enter the **Justification**: why the data is needed and what business outcome it supports.
5. Enter the required **Start date** and an optional **End date**. The end date cannot precede the start date.
6. Review the request summary and select **Submit request**.

For example, a purpose might explain the planned analysis, while the justification explains how that analysis supports a retention decision. Be specific enough for each product owner to assess the request.

While submitting, a visible progress panel explains that the contract and requested
data specifications are being prepared and saved. Requests with multiple Data
Products or large schemas can take a little while. Keep the page open; submission
and editing controls are disabled to prevent duplicate requests. After 10 seconds,
the panel reassures you that it is still waiting for the server. It does not show
an estimated completion time or percentage.

After the server confirms the save, the application shows the saved contract, requester, submission time, dates and actual approval progress. Keep its reference for later discussion. Refreshing the confirmation reloads the saved request rather than submitting another one.

If submission fails, the form retains your entries for correction or retry. If saving succeeds but the confirmation cannot load, use the detail retry or My requests to find the saved contract before creating another request.

## Track and understand the contract

The contract catalogue and My requests share the standard full-width landing-page
hero, integrated overlay breadcrumb and leading entity icon. Data Use Contracts
use a cyan theme and scroll icon, with original text-free artwork showing connected,
sealed document panels. Status colors and approval controls remain unchanged.

Open **My requests** to see your own submissions. Every signed-in user can open **Data Use Contracts** from their profile menu to browse the shared catalogue, including contracts requested by other people.

![My requests overview showing summary counts, filters and two pending contracts.](screenshots/my-requests.png)

_Screenshot of My requests in the running application. This demonstration account currently has two pending submitted contracts._

Search contracts, filter by **Status**, **Use case** or **Domain**, and sort by submission date, start date, end date or status. Use pagination for further results. Summary counts describe the full scope of the overview, independently of its table filters; My requests counts only your own submissions.

Select a contract reference to open its details. Review:

- The Use Case, requester, submission date and requested period.
- The purpose and justification; expand longer text when needed.
- Every included Data Product and its assigned approval owner.
- Individual approval states, decision comments and dates when present.
- Overall approval progress and any recorded administrator override.

All signed-in users can discover and read every contract, including its purpose, justification, requester, dates, products and approval decisions. Requester, owner, domain and administrator assignments are not read filters. **My requests** and **My tasks** remain personal filters; reading a contract never grants authority to edit it, decide an approval or mark it Implemented.

## Delete a contract as an Administrator

Enabled Administrators see a trash button at the right of each overview row.
Select it, review the contract reference and Use Case in the confirmation dialog,
then select **Delete contract**. Cancel or Escape leaves the contract unchanged.
The list and summary refresh after successful deletion, retaining active filters.

Deletion permanently removes the contract, its product approvals and all ODCS
revisions, including implemented contracts. It preserves the Use Case, Data
Products, users and audit history. Submitted access-request reviews remain
submitted and cannot recreate the deleted contract. Deletion does not revoke
access in external source systems. Contracts referenced by protected records,
such as Data Issue subjects, cannot be deleted; the dialog displays the error.

The API independently enforces enabled Administrator access:
`DELETE /data-use-contracts/{contract_id}` returns `204` with no body, `403` for
unauthorized users, `404` for missing contracts and `409` for protected references.
Apply Alembic revision `0128_duc_deletion` before using this action:
`cd server && uv run alembic upgrade head`.
The migration adds a transaction-local deletion marker and a narrow exception
to the revision-delete guard. Revision edits and standalone revision deletion
remain prohibited. All deletion steps and their audit records commit atomically.

## Understand status and approval progress

Each included product has its own approval: **Pending**, **Approved** or **Rejected**. The overall contract combines those decisions.

| Overall status  | Meaning                                                                                                               |
| --------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Pending**     | No product has been rejected and at least one approval is pending. The underlying contract status is called Proposed. |
| **Approved**    | Every included product has been approved.                                                                             |
| **Rejected**    | At least one product has been rejected, even if other decisions are still pending.                                    |
| **Implemented** | A separate lifecycle state recording implementation. Approval does not automatically set this state.                  |

For example, if two of three products are approved and one is pending, the contract remains Pending. If one product is rejected, the contract is Rejected regardless of approvals for the others.

The current interface does not provide an action to mark a contract Implemented. A contract's dates and approval state do not automatically provision or withdraw access in a source platform. Coordinate practical access arrangements with the responsible owner.

## Review requests as a Data Product Owner

See [Roles and Responsibilities](roles-and-responsibilities.md#requesters-and-contract-approval-owners) for how requester and approval-owner duties differ from domain governance.

Open **My tasks** to find your pending product approvals. Search, filter by domain and sort by oldest, newest or needed-by date as useful.

1. Open **Approve** or **Reject** for the relevant task.
2. Review the exact Data Product, Use Case, purpose and justification in the confirmation dialog.
3. Add an optional approval comment, or a required reason for rejection.
4. Confirm the decision.
5. Check the refreshed task list and summary.

One task represents one product approval, not necessarily a whole contract. The summary counts actionable pending approvals and all-time approved and rejected approvals assigned to you.

The responsible owner is recorded when the request is submitted. Changing the current product owner does not transfer an existing approval. Being the requester or owning another product in the same contract does not grant authority to decide for someone else.

Completed decisions cannot be overwritten. If another person has already decided while your dialog was open, refresh the information instead of repeating a stale decision. Other owners may still decide their pending approvals after a rejection, but their approvals cannot reopen the rejected contract. Implemented contracts have no actionable owner approvals.

## Administrator approval overrides

An administrator can explicitly approve a pending product association from contract details:

1. Open the contract and select **Manage approvals**, or find the product's pending approval in the products table.
2. Select the actionable **Pending** approval.
3. Review the product and Use Case in the confirmation dialog.
4. Enter the required reason and confirm the approval.

The decision records the administrator as the actor and identifies it as an override. It does not change the owner originally assigned to that approval. The overall contract is recalculated using the same rules as an owner decision.

For revision-bearing contracts, administrators may also commit a Product-specific
addendum before approving: Include/Exclude/Mask column decisions, approved masking
configuration, structured table row filters and Product usage restrictions use the
existing addendum API. This produces an immutable revision attributed to the
administrator, preserves the original owner assignment, and reopens only affected
approval fingerprints. An addendum cannot bundle changes to another Product or
expand the requested schema. The explicit admin approval endpoint, required reason,
expected revision and scope fingerprint remain mandatory for the final decision.

An override cannot replace a completed approval or rejection, cannot approve an implemented contract, and cannot remove a rejection elsewhere in the contract.

## Changes after submission

The current contract detail page does not offer a form for editing submitted information. The application's supported update rules allow the requester or an administrator to replace purpose, justification and dates only while **every** product approval is still pending and the contract is not Implemented.

The Use Case and included products are fixed after submission. Do not assume they can be changed by editing a product or Use Case elsewhere. If the requested scope is wrong, discuss a new request with the responsible owner; the current page has no cancellation, reopening or product-replacement control.

## Keep the business context consistent

Before requesting data, review the [Data Product definition and assets](data-products.md#assess-a-data-product), the [Use Case objective](use-cases.md#find-and-review-a-use-case) and relevant [Business Terms](business-terms.md). Those descriptions help owners assess a request, while the contract records the decision for the stated use.

Return to the [Marketplace guide](README.md), or consult the [domain glossary](../GLOSSARY.md) for detailed governance rules.

## ODCS revision storage

The backend has additive storage for immutable ODCS revisions, owner-specific
structured policies and product approval fingerprints. Historical contracts may
have no ODCS revisions. This storage does not add UI actions, generate ODCS,
change the approval workflow or provision source access. See the
[Task 1 persistence inspection and design](data-use-contract-odcs-persistence.md)
for ownership joins, immutable boundaries, policy formats and migration details.

## Revision and policy APIs

Authenticated backend APIs now provide immutable ODCS draft snapshots, revision
history and comparisons, official pinned-schema validation and structured
owner-scope policy validation. These APIs preserve the current UI and approval
workflow: a draft is not approval, effective terms or provisioned access. See the
[revision API guide](data-use-contract-revision-api.md) for typed routes, examples,
concurrency rules and authorization boundaries.

## Initial ODCS capture on submission

New submissions automatically capture one consolidated, validated ODCS v3.2.0
document as immutable requested Revision 1. Every requested column starts as
Include; owner assignments remain Pending, with no effective or implemented
access. Missing or ambiguous physical metadata rolls back submission. Existing
contracts without revisions remain readable. The [generation guide](data-use-contract-generation.md)
documents the inspected relationships, canonical locations, Marketplace custom
properties, retry keys, supported types, representative example and upgrade process.

## Revisioned owner review (Task 4)

Validated ODCS v3.2 contracts now use immutable owner addendums and approval
events. Owners confirm their exact Product fingerprint; the last required
approval revision becomes effective atomically. Historical contracts without
revisions retain their original decision behavior. See
[owner review, policy controls, amendments and API contracts](data-use-contract-owner-workflow.md).
No physical access is provisioned and implemented access is not advanced.

## ODCS detail workspace

The detail page keeps Overview and Data products and adds Data contract and
Revisions. The schema explorer uses stable bindings from the selected persisted
revision, with source-qualified physical locations and captured classifications.
Copied pending approval owners receive an explicit backend `can_edit_scope`
capability; other scopes and historical revisions remain read-only. Save validates
and confirms a revisioned addendum. Approval confirms the reviewed Product
fingerprint, cannot silently approve unsaved edits and preserves independent owner
decisions. Stale writes retain edits for explicit recovery.

Current, effective approved and implemented versions are shown separately. A
large YAML modal supports revision selection, read-only syntax coloring, line
numbers, search, copy and download of the complete persisted document. Full-width
comparison uses the backend semantic diff with labeled red/green before/after and
amber masks. Historical Contracts without revisions retain their existing details
and approvals. See [UI/component and API usage documentation](data-use-contract-ui.md)
and [Contract design principles](design/design-principles-data-use-contracts.md).

## Review overview API additions

`GET /data-use-contracts` retains its existing pagination, requester, search, status,
Use Case and participating-product domain semantics. It additionally accepts
`odcs_state=requested|under_amendment|awaiting_approval|approved|implemented|rejected` and
`sort_by=last_activity_at`. `pending_my_approval=true` uses actionable copied-owner
responsibilities, including reopened review, and excludes uncommitted drafts.

Each row adds `odcs` (current/effective/implemented revision summaries, derived
workflow and committed addendum count), `approvals` (copied owner, per-product state,
decision timestamp and reapproval indicator), `owner_approval_summary`,
`requires_my_review`, `review_data_product_id` and `last_activity_at`. Existing
`approval_summary` remains a per-product count for backward compatibility. Scope
summaries contain revision number, persisted validation state and nullable schema
counts; they do not expose YAML, source locations, policies or filter parameters.

`GET /data-use-contracts/summary` adds `my_reviews` and `my_requests` to the existing
mutually exclusive lifecycle counts. The `requested_by_me` option still narrows the
whole summary for the standalone personal route. Ordinary overview tabs use the
unfiltered authorized summary so counts remain stable while searching.

Both routes retain human-session authentication and catalogue read policy. Agents
remain separately attributed and receive no human review responsibilities. Existing
revision/YAML APIs and explicit administrator override authorization remain unchanged.
The list uses bounded batch reads for the selected page; revision evidence and
activity aggregates do not issue per-row requests. No migration is required.
Detailed count and workflow definitions are in [the UI contract](data-use-contract-ui.md#odcs-review-overview).

Detail responses also include per-product `can_review`, derived from the same
committed-snapshot and copied-owner rules as the overview. It is separate from
`can_edit_scope`: after another owner rejects, a still-pending owner may decide
without editing scope. Review links focus the authorized product's teleported
review controls; unsupported or unauthorized product identifiers grant no controls.
