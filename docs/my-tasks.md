# My Tasks

[Marketplace guide](README.md) → My Tasks

**My tasks** is an action dashboard for Data Product ownership acknowledgments and Data Use Contract product approvals. Select **Open actions** or **Completed actions** to switch the whole page between work awaiting your action and decisions you completed. The selected summary combines both task types, and the task tabs show the corresponding count for each type, including zero. Select a task tab to focus on that type without expanding both lists at once. Switching status preserves the selected task type.

The overview uses the shared full-width landing hero and integrated overlay
breadcrumb. Original text-free checklist artwork accompanies the cyan Data Use
Contract scroll icon and theme. Task counts, status colors and decision controls
retain their existing meaning.

## Acknowledge Data Product ownership

When someone assigns a Data Product to you, open **My tasks**, select **Ownership acknowledgments**, and choose **Acknowledge** for that product. A small dialog asks for your **Motivation**: briefly explain why you accept responsibility, then choose **Acknowledge** to confirm or **Cancel** to leave the request pending. The motivation is required, limited to 2,000 characters, and stored with the Data Product. The request disappears once accepted. Self-assignment is automatically acknowledged. Changing the owner starts a new acknowledgment for the new owner, unless they assign the product to themselves. Other edits preserve the existing decision. Only the currently assigned owner can accept, including when the assigner is an administrator. Existing assignments without recorded acceptance start pending.

## Understand what a contract task represents

One task represents one product approval within a contract. A contract containing three products can create approvals for several owners, or several approvals for the same owner. The queue contains actionable pending approvals assigned to your stored owner identity, excluding Implemented contracts.

The responsible owner is captured when the request is submitted. Becoming the product owner later does not move its historical approvals into your queue. A Steward or Data Domain Owner assignment does not independently grant approval authority. See [Roles and Responsibilities](roles-and-responsibilities.md#requesters-and-contract-approval-owners).

## Find a request to review

Open **My tasks** from the navigation or profile menu. Select **Data Use Contract approvals** to search the queue, filter by Data Domain, and use the available sort options: **Oldest first**, **Newest first** or **Needed by**. Page through further rows when necessary. Select **Ownership acknowledgments** to see ownership tasks and confirm responsibility for assigned Data Products.

The open-actions summary and signed-in profile menu show the combined count of outstanding ownership acknowledgments and actionable contract approvals assigned to you. When actions are outstanding, the same combined count appears beside your profile icon in the navigation. The category counts are independent of contract search and filters, so changing the DUC queue search does not change the number of open actions.

The **Completed actions** view lists ownership acknowledgments you completed and individual Data Use Contract decisions made by you. A contract's overall status is not used as a substitute for your own approval decision. Completed rows are read-only; use the Data Product, Use Case or contract links for more context. The navigation and profile badges continue to count open actions only.

Ownership assignment history is recorded from the task-history rollout onward. Previously completed acknowledgments cannot be reconstructed because older records retained only the current acknowledged flag, not who acknowledged it or when.

Ownership history is ordered by most recent completion, with task identity breaking ties. Open assignments without a completion date are ordered by newest task first.

An empty category means there is nothing awaiting your action in that queue. In the DUC tab, clear filters to distinguish an empty queue from a filtered-out result. If you expected an older request, check who was assigned when it was submitted.

## Make a decision

1. Select **Approve** or **Reject** for the correct product approval.
2. Read the product, Use Case, purpose, justification and requested period in the dialog.
3. Follow the linked context when you need to understand the proposed use more fully.
4. For approval, add a comment if useful. For rejection, provide a non-blank reason.
5. Confirm the decision and check the refreshed queue and summary.

Assess the specific proposed use. Certification or another owner's approval does not make your own decision unnecessary. A recorded approval does not provision a source-platform account or execute a data transfer.

Completed decisions cannot be overwritten. If another person or an administrator completed the approval while your dialog was open, refresh and inspect the saved outcome. Do not repeatedly submit a stale decision.

## Understand the effect on the contract

Every product must be approved for the overall contract to become Approved. One rejection makes the overall contract Rejected, including when other approvals remain pending. Other assigned owners may still decide their pending approvals, but later approvals do not remove the rejection.

Implemented contracts do not accept further owner decisions. Administrators have a separate, reasoned override for pending approvals; the ordinary queue does not provide a general reassignment or override control.

See [Data Use Contracts](data-use-contracts.md) for the complete lifecycle and [My Requests](my-requests.md) for the requester's view.
