# From Discovery to Governed Use

[Marketplace guide](README.md) → From Discovery to Governed Use

This walkthrough connects catalogue discovery, business understanding, a Use Case and owner decisions. It uses a hypothetical customer-retention analysis as an example; it does not claim that a particular product or contract already exists in your environment.

## 1. Explain the business outcome

An analyst wants to understand which customer groups may need additional retention support. Begin with the decision the analysis should inform, the intended audience and the period of use.

Search for customer and retention wording or discuss the need with [Ask the Agent](agentic-chat.md). Follow the returned catalogue sources rather than selecting a product solely because its title sounds relevant. See [Search and Discovery](search-and-discovery.md).

## 2. Assess the candidate products

For each candidate [Data Product](data-products.md), review its definition, domain, named owner, lifecycle, certification and update frequency. Follow linked Assets to understand technical coverage and provenance. Inspect lineage where recorded dependencies help explain how the data is produced.

Use [Business Terms](business-terms.md) to check what Customer or Retention means in the relevant glossary. Similar labels can have different scopes. Consult the appropriate Steward or owner when meaning, completeness or suitability remains unclear.

A Certified badge is one recorded quality signal. It does not establish suitability for every purpose, replace the business definition or grant usage permission.

## 3. Select the Use Case

Choose an existing [Use Case](use-cases.md) that accurately represents the objective. If none fits, a person with the required domain authority can create one with its objective, expected value, owner and domain.

A discovery link between a product and a Use Case provides context. It is separate from a Data Use Contract and does not record approval. Multiple contracts may serve the same Use Case.

## 4. Submit the intended use

From a product, choose **Request access**, or begin a contract from the Use Case or **My requests**. Select exactly one Use Case and one or more distinct products.

Write a purpose describing the analysis and a justification explaining the decision it supports. Set the start date and optional end date, and check that the selections express the full requested scope before submitting.

For example, the purpose might describe a six-month retention analysis; the justification might explain how its results guide service prioritisation. Avoid relying on a broad phrase such as “reporting” when owners need a more specific explanation.

The submitted contract captures a separate approval owner for each product. Keep the saved reference and follow it through [My Requests](my-requests.md).

### Prepare the request with the agent

The agent can help gather an existing Use Case Activity, selected Products, purpose, justification and dates. To save the review, send the [explicit save command and confirmed details](agentic-chat.md#save-an-access-request-review). Open **Review access request** and check the named scope and approval owners before selecting **Submit request**. Preparing a review alone does not create a contract or start approvals.

The review belongs to the requester; even an administrator does not receive a general right to confirm someone else's review. The built-in model prepares the review but has no native submission tool. Refreshing a submitted review restores the saved receipt rather than creating another contract.

An external MCP client has a separate explicit-confirmation submission action using the same saved request key. See [governed MCP requests](mcp.md#governed-access-requests). A changed scope or changed owner can require a new review rather than replaying an outdated confirmation.

## 5. Obtain product-owner decisions

Assigned owners review their pending approvals in [My Tasks](my-tasks.md). Each assesses the same stated use in relation to their product, records approval or rejection, and supplies a rejection reason when applicable.

All included products must be approved for the contract to become Approved. One rejection makes it Rejected even if other approvals remain pending. Decisions are retained and cannot be overwritten through the normal workflow. An administrator's permitted pending-approval override requires an explicit recorded reason.

If the intended use needs substantial correction, discuss the next request with the responsible parties. The current page has no cancellation, reopening or replacement of the selected products or Use Case.

## 6. Arrange technical access and implementation

After approval, coordinate source-platform access, delivery and practical implementation with the responsible owner and technical teams. These arrangements happen outside the currently implemented contract workflow.

The application does not automatically create a database account, grant a source permission, deliver a dataset, or revoke access when a contract end date passes. Approval does not automatically move the contract to Implemented, and the current interface has no action for that transition.

Confirm that the practical use matches the approved purpose and period. If business needs change, review the change with the relevant owners; a previous approval is not evidence that a different use has been assessed.

## 7. Keep the business context current

Data Stewards and owners should maintain definitions, product context and accountabilities through their permitted workflows. Technical operators maintain discovery and indexing freshness. A changed product owner does not rewrite the owner captured on an existing approval.

Use the contract for the recorded usage decision, the catalogue for current descriptive context, and the source platform for technical access. [Roles and Responsibilities](roles-and-responsibilities.md) identifies who is accountable at each step.
