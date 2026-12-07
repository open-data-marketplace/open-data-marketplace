# Use Cases

[Marketplace guide](README.md) → Use Cases

A Use Case describes a business scenario in which data supports a challenge or desired outcome. It explains the business objective and accountable owner. It gives a [Data Use Contract](data-use-contracts.md) the context needed to assess why particular [Data Products](data-products.md) are requested.

A Use Case describes the outcome; each contract records a particular request to use data for that outcome. One Use Case can have several contracts.

## Find and review a Use Case

1. Open **Use cases** from the marketplace navigation.
2. Search for the scenario and filter by **Domain**, **Status** or **Type**.
3. Sort by **Name (A-Z)**, **Name (Z-A)** or **Recently updated**.
4. Open a Use Case to review its details.

If no results match, clear filters or try broader business wording.

![Use Case detail page showing business information, Data Use Contracts and supporting Data Products.](screenshots/use-case-details.png)

_Screenshot of an existing Use Case in the running demonstration catalogue. Contract tables and product counts cover the shared catalogue, subject to the selected filters and pagination._

On **Overview**, review:

| Information            | What it tells you                                                                                        |
| ---------------------- | -------------------------------------------------------------------------------------------------------- |
| **Description**        | What the business scenario involves.                                                                     |
| **Business objective** | The problem or opportunity it addresses.                                                                 |
| **Owner**              | The person responsible for the Use Case.                                                                 |
| **Domain**             | The business area responsible for its management.                                                        |
| **Type**               | Offensive or Defensive: the business emphasis of the scenario.                                           |
| **Status**             | Proposed, Active or Retired. New Use Cases default to Proposed.                                          |

As business guidance, use **Offensive** for scenarios focused on creating value or opportunity, and **Defensive** for scenarios focused on protection, control or obligations. These labels do not set approval requirements or access rights.

## Create or edit a Use Case

Administrators, the domain's functional owner and people holding Steward, Lead Data Steward or Data Domain Owner responsibility in that exact domain can create and edit its Use Cases. Being the named Use Case Owner alone does not grant editing authority.

1. Select **Create new use case** in the catalogue.
2. Enter a name, description and business objective.
3. Choose an existing domain and owner, and select the type and status.
4. Optionally assess **Strategic importance**, select its controlled **Strategic drivers** and explain the **Strategic justification**. High and Critical require a nonblank reason.
5. Select **Create use case**.
6. When using the existing Use Case editor, update the same information and select **Save changes**.

Non-administrators create Use Cases with themselves as owner. Only administrators can transfer ownership later. Moving a scenario to another domain requires management authority in both domains.

MCP clients can also use [`create_use_case`](mcp.md#create-a-use-case-use_case_create).
Human callers keep these rules. Independent agents need an explicit **Create use
case** grant and a Steward or Lead Data Steward role in the exact assigned domain;
they select an existing human owner, and the Change audit attributes creation to
the agent, not its credential issuer. The tool creates metadata only, not a Data
Use Contract or data access.

Write the objective and value so a reviewer can understand the reason for requesting data. For example, “Identify customers at risk of leaving so the retention team can prioritise outreach” explains a business need more clearly than “Build a dashboard.” This is illustrative wording, not a required template.

Authorized editors can open **Actions → Edit use case** on the detail page.

## Draft a Use Case from context

On **Create a use case**, optionally select a **Data domain**, then choose **Generate from context**. When selected, its current name and description provide additional business context for the draft. Paste a brief, email or meeting notes into the rich-text dialog. Bold, italic and bulleted-list formatting are available; pasted scripts, images and embedded content are discarded. Up to 20,000 characters of text can be submitted.

Choose **Validate context** to prepare a name, description and business objective, plus strategic importance, controlled drivers and justification when supported by your notes. Missing evidence leaves the strategy unclassified; financial benefit alone never determines importance. High and Critical suggestions require justification. After validation succeeds, choose **Close and fill fields** (or close the dialog) to apply the narrative fields and fill strategic suggestions only when no strategic fields have already been selected. Existing manual strategic selections are preserved. Review and edit them before choosing **Create use case**. Domain, owner, type and status remain unchanged. Closing before successful validation leaves the form untouched. Editing the pasted context invalidates the previous result, and opening the dialog again retains the context but requires a fresh validation before replacing subsequent form edits.

Generation uses the existing server-side AI configuration. It is available only to users authorized to create a Use Case. Unavailable AI configuration, provider failures and invalid inputs are shown in the dialog without changing the form. Neither validation nor closing the dialog saves a Use Case or submits an access request.

![Rich-text context dialog before validation.](screenshots/use-case-context-dialog.png)

![Use Case fields populated after live AI validation and closing the dialog.](screenshots/use-case-context-prefilled.png)

_These screenshots show the implemented flow using an authenticated demonstration account and real AI generation. No Use Case was saved during capture._

The authenticated `POST /use-cases/validate-context` endpoint accepts `{ "context": "business context", "domain_id": 2 }` (`domain_id` is optional or null) and returns `name`, `description`, `business_objective` and optional `strategic_importance`, `strategic_drivers`, `strategic_justification`. Generated strategy uses the same validation as normal authoring. Assessor identity/date cannot be generated; the authenticated author is assessed only through the existing explicit save workflow. The server loads the selected domain’s name and description from the catalogue; an unknown domain returns 404. It rejects blank or excessive context or non-positive domain IDs with 422, unauthorized authors with 403, unavailable/busy generation with 503, timeout with 504 and unusable provider output with 502. This endpoint shares the expensive-request rate limit with other AI operations. TypeScript contracts are generated from its OpenAPI schemas using `client/scripts/generate-domain-type.mjs`.

## Business meaning and supporting products

**Related information** on Overview links to Business Terms associated with the scenario. Read those definitions to check that the people requesting and supplying data share the same interpretation.

These associations refer to existing terms and do not change their definitions. The current Use Case form does not provide a Business Term selection control, although existing associations can be displayed. See [Business Terms](business-terms.md) for how definitions are maintained.

The **Data products** section lists distinct products included in all Data Use Contracts for this Use Case. **Used in contracts** counts those contracts, including their different statuses. A listed product is therefore not proof that every requested use has been approved or implemented.

The marketplace also supports direct discovery links indicating that a product supports a Use Case. Those links are separate from the contracts shown on this page and do not authorise data use.

## Request data for the outcome

1. On the Use Case detail page, select **Create Data Use Contract**.
2. Confirm the preselected Use Case; it can be changed before submission.
3. Choose one or more Data Products, explain the purpose and justification, and enter the requested dates.
4. Submit and track the request in **My requests**.

Follow the [Data Use Contract guide](data-use-contracts.md#submit-a-request) for the complete process. If the scenario does not yet exist, create it first or work with an authorised colleague to record it.

## Review contracts and progress

Open **Data use contracts** to see readable requests for this Use Case, including their reference, purpose, products and overall status. Use the table's pagination to review further records.

The **Data products** section also has pagination. Product names open their product details; contract references open their contract details. Administrators can open the filtered full contract overview when available.

Every signed-in user can read all contracts for this Use Case. An empty section means no records match the current filters or page; it is not an ownership-based read restriction. Approval and maintenance rights remain separate.

A Use Case status and a contract status express different things. **Active** describes the business scenario. **Approved** describes owner decisions on one contract. Neither label itself provisions access to the source data.

Return to the [Marketplace guide](README.md), review [Data Products](data-products.md), or continue to [Data Use Contracts](data-use-contracts.md).

## Business Value API

Business Values are individual benefits of a Use Case. The compact Business value card appears above Related information. Select Add value or Propose with AI to open the shared benefit editor. The legacy expected-value field has been removed from Use Case payloads. See [Business Values](business-values.md) for review, provenance and suggestion behavior.

Authenticated readers can use `GET /use-cases/{id}/business-values` and `GET /business-values/{id}`. Domain editors can create with `POST /use-cases/{id}/business-values`, partially edit with `PATCH /business-values/{id}`, and delete with `DELETE /business-values/{id}`. Fields use the existing snake_case API convention. The parent Use Case comes from the create URL and cannot be changed by PATCH. A missing parent or benefit returns 404; denied writes return 403. Create returns 201, reads and updates 200, and deletion 204.

Create requires `name`, `value_type`, `category`, `frequency`, `impact`, and `source`. Quantitative benefits require a non-negative `estimated_value` (18 digits, two decimal places) and `unit`; qualitative benefits require both to be null. Recurring benefits require `recurrence_period`; one-off benefits require it to be null. Optional `description` holds the explanation. Invalid input returns 422. Decimal estimates serialize as strings to preserve precision.

Create, read and update return an `ETag` header and `row_version`. PATCH and DELETE require that ETag in `If-Match`: omission returns 428, a stale version 412, and malformed syntax 400. Changes are audited in the same transaction.

Migration `0066_business_values` preserves non-blank legacy `expected_value` narratives as manually sourced qualitative benefits (Other, One-off, Medium). Downgrade restores the legacy field as LONGTEXT and retains descriptions plus full benefit metadata as JSON before removing the benefit table. This preserves information but cannot retain structured CRUD after rollback.


## Strategic importance

Strategic importance captures manual business criticality independently of Business
Value benefits. A Use Case without financial benefits may still be **Critical**.
Choose **Critical**, **High**, **Medium** or **Low** in Create/Edit. The selector
explains each level; High/Critical require justification. Choose multiple registered
drivers such as Regulatory & Compliance or Operational Resilience.

The detail card shows the assessment, drivers, justification, last assessment date
and actual assessor. **Not yet assessed** means no importance classification exists;
it is never silently treated as Low or Medium. Unrelated edits do not change the
assessment date. The existing domain edit permissions apply, including for human
MCP clients. Independent agents cannot impersonate a human assessor.

See [Strategic assessments](use-case-strategy.md) for definitions, controlled driver
codes, REST/MCP fields, partial-update validation and combined filtering semantics.

## Portfolio overview

The overview now combines strategy, stored benefits and potential Data Quality
exposure in Cards or List, with six entries per server page. The hero KPIs describe
the full filtered population. Search, Domain, Status and Strategic importance sit
beside More filters for drivers, Type, DQ exposure and value availability. Filters,
sort, page and presentation are restored when returning from detail.

Product counts use visible direct supporting links across eligible lifecycle
states, separately from the detail page's contract-based usage. DQ indicators
explain potential dependency exposure; open the indicator for its breakdown and
Product links. Missing evidence is never Green. Annual value uses eligible yearly
financial estimates only and explicitly shows Partial or Unavailable where needed.
See [the overview contract](use-case-overview.md) for eligibility, visibility,
filter and sort definitions.

The overview **Ask AI** inspiration panel can inspect recorded strategic metadata through its existing Use Case detail tool. It distinguishes saved assessments from suggestions and financial estimates, and does not invent portfolio or Data Quality metrics.
