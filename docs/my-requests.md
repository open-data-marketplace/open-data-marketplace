# My Requests

[Marketplace guide](README.md) → My Requests

**My requests** brings together the Data Use Contracts you submitted. Use it to find a saved request, understand progress and follow up with the relevant approval owner. It does not list every request involving a product or Use Case you own.

## Find a submitted contract

Open **My requests** from the navigation or profile menu. Search the listing, filter by **Status**, **Use case** or **Domain**, and sort by submission date, start date, end date or status. Use pagination to inspect further results.

The summary cards describe your full request scope independently of the table's filters. A zero-row filtered table can coexist with non-zero summary counts. Clear filters before concluding that a saved contract is missing.

Data product chips use a stronger background and text color when you hover a table row, keeping them distinct from the row highlight in both themes.

Hover or focus a Data Product chip to preview its description and linked asset counts.
The preview fits its contents whether it opens above or below the chip; scrolling
appears only when its contents exceed the available viewport height.

![My requests with summary cards, filters and two pending contracts in the demonstration account.](screenshots/my-requests.png)

This screenshot shows the current demonstration account with two pending submitted contracts. Your environment may contain different records and counts.

## Read progress at product level

Select a contract reference to open its saved details. Check the Use Case, requester, submission time, purpose, justification and requested dates. Then review each included product, its assigned approval owner and its individual decision.

| Overall status | What to do next                                                                             |
| -------------- | ------------------------------------------------------------------------------------------- |
| Pending        | Identify the remaining pending owners and discuss any information they need.                |
| Approved       | Coordinate practical access and implementation with the responsible parties.                |
| Rejected       | Read the rejection reason and discuss whether a differently scoped request is appropriate.  |
| Implemented    | Treat this as a separate recorded lifecycle state; it is not automatically set by approval. |

Two approvals out of three do not authorise the remaining product. A rejection keeps the contract Rejected even if a different owner approves afterwards. [Data Use Contracts](data-use-contracts.md#understand-status-and-approval-progress) explains these aggregation rules.

## Submit or correct a request

Use **Request new contract** to begin another request. You can also begin from a Data Product or Use Case with that record preselected. Review all selections before submission.

The current detail page has no editing form for saved purpose, justification or dates. The supported API allows the requester or an administrator to update those fields only while all product approvals are pending and the contract is not Implemented. Product membership and Use Case remain fixed. The page has no cancellation or reopening action.

If you are unsure whether submission succeeded, search My requests before creating a duplicate. A confirmation-loading failure can occur after the contract was saved.

A review prepared by [Ask the Agent](agentic-chat.md) is not yet a submitted contract. Open its **Review access request** card, inspect the scope and approval owners, and select **Submit request** before expecting a contract in My requests. Refreshing the submitted review restores its existing receipt. See [the guided submission flow](governed-data-use.md#prepare-the-request-with-the-agent).

## Visibility and follow-up

All signed-in users can read every submitted contract through the shared Data Use Contracts catalogue. My requests filters that catalogue to your own submissions; requester and approval-owner assignments continue to govern changes and decisions.

Approval assignments are captured at submission and do not follow later product-owner changes. If an approver is unavailable, discuss the request with the application administrator; a permitted administrator override is explicit, reasoned and recorded. It cannot replace a completed rejection.

For what happens after approval, follow [From Discovery to Governed Use](governed-data-use.md). Approval and dates do not automatically grant or revoke source-platform access.
