# Data Products

[Marketplace guide](README.md) → Data Products

A Data Product is a collection of data assets made discoverable for consumers. Its description explains what it contains, which business area it belongs to, how often it is expected to be updated and who is responsible for it. Linked Business Terms provide a shared understanding of its meaning.

Use this guide to [find a product](#find-a-data-product), [assess it](#assess-a-data-product), [request its use](#request-use-of-a-data-product) or [maintain its information](#create-or-edit-a-data-product). For the wider marketplace context, return to the [introduction](README.md).

## Find a Data Product

The catalogue uses the shared landing-page hero layout, with an integrated overlay
breadcrumb, leading product icon, title alignment and responsive content gutters.
Its summary metrics and search controls retain their catalogue-specific behavior.

You can also describe your business need in [Ask the Agent](agentic-chat.md), then open a sourced product record to assess it.

1. Open **Data products** from the marketplace navigation, or search from the marketplace home.
2. Select **Ask AI** beside **Create data product** to describe a use case or information need in a chat panel. The assistant searches metadata the signed-in user can access; it does not create or change products. Open a recommended product from its result card. The conversation uses the existing [Ask the Agent](agentic-chat.md) service and history.
3. In the Data Products catalogue, search using a product name, words from its definition, a domain, a product type or an owner's name.
4. Filter by **Domain**, **Status**, **Publication method** or **Data quality**. **More filters** includes **Ownership**, **Product type**, **Certification** and **Classification**. Select **Ownership → My data products** to show products where you are the assigned Data Product Owner, or use **My data products** in the profile menu to open the catalogue with this filter selected. Combine filters to focus the results; **Clear all** returns to the full catalogue.
5. Sort by **Name (A-Z)**, **Name (Z-A)** or **Recently updated**.
6. Select a product name to open its details.

If no results match, clear filters or broaden your search. The catalogue can contain products at different lifecycle stages; finding an entry does not establish that it is ready for your intended use.

The four summary metrics count matching major-version catalogue entries, current
Published entries and known steward/programmatic creation routes. They include
all matching pages; unpublished entries can contribute to creation-route counts.
The **Data quality** dropdown supports Healthy, Needs attention, Critical and
Not assessed. Multiple selected outcomes are alternatives.

Use **Group by family** to keep matching majors together across pages. **Latest
published major only** selects the highest visible published major before other
filters; it does not fall back when that major fails a filter. **Columns** remembers
personal display preferences. Search, filters, sort, version scope, grouping and
page return when navigating back from product details.

**YAML** opens the stored ODPS product declaration, including its historical
releases. This is separate from a consumer's Data Use Contract. An unpublished
entry has no formal declaration; unavailable publication evidence is reported
explicitly. See [the catalogue API and scope contract](data-product-catalog-api.md).

In public access mode, quality scores, filters and details are available without
signing in for published Data Products. The **Data Quality** landing page is also
public. This does not publish draft Products or grant permission to change
checks or ingest results. Private deployments still require sign-in.
Select a Quality indicator in either the Overview preview or the full Data Assets
table to open **Data Asset Quality** for that individual Asset. The dialog shows
the Asset name, type and authorized physical path, its direct score, coverage and
check counts, and current checks with separate severity, outcome, measurement,
threshold and last-run information. Anonymous catalogue views do not disclose
connector paths; the dialog explicitly marks unavailable paths instead.

Checks are shown five at a time, prioritizing failed, warned, error, passed and
not-evaluated checks. Missing, stale and technical execution errors are distinct
from failed checks. Assets without usable evidence remain **Not assessed**, never
zero percent. **Open asset Data Quality tab** leads to the existing full
read-only quality tab and historical evidence. Escape, the close control or the
backdrop dismisses the dialog and restores focus to its indicator.

The right-column **Data quality** card and its **View quality details** action
remain Product-wide: the Product score is the equal-weighted average of valid
directly linked Asset scores, not an average of their individual checks. Opening
an Asset dialog never substitutes hierarchical quality evidence or Product totals.

## Assess a Data Product

![Data Product overview showing its definition, ownership, governance information and linked assets.](screenshots/data-product-details.png)

_Screenshot of the Customer Profile Data Product overview, showing its actual definition, ownership, lifecycle, certification and linked assets in the demonstration catalogue._

Start with **Overview** and answer these questions:

| Question                          | Where to look and what to consider                                                                                                                       |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Does this product meet my need?   | Read the definition for its contents and purpose. Check relevant Business Terms before assuming a familiar label has the meaning you expect.             |
| Which business area manages it?   | Follow the domain link to understand its business context. See [Data Domains](data-domains.md).                                                          |
| Who can explain it?               | Review **Ownership** for the Data Product Owner and, when available, the Data Domain Owner. Select a person's name to view their details.                |
| How is it organised?              | Review the Data Product type: source-system aligned, subject-oriented or use case-specific.                                                              |
| How often should the data change? | Review **Update frequency**: real-time, hourly, daily, weekly, monthly or one-off extract.                                                               |
| How current is its description?   | **Last updated** records when the product record was saved. It does not establish when the underlying data was refreshed.                                |
| What does it contain?             | Review **Data assets** on Overview for a preview, or open **Data assets** to see all linked technical objects. These are catalogue descriptions, not sample data rows. |
| Is it appropriate to use now?     | Check the [lifecycle and certification](#understand-lifecycle-and-certification), then discuss suitability with the owner where needed.                  |

The three product types describe how the collection is organised:

- **Source-system aligned:** organised around a source application or platform.
- **Subject-oriented:** organised around a reusable business subject.
- **Use case-specific:** assembled for a particular business scenario.

Open **Business terms** to review the product's business meaning. Every signed-in user can open **Data use contracts** to see all catalogue contracts containing this product, including other people's requests. Pagination and filters bound the display; ownership does not hide contracts or grant approval rights.

Use **Add to favorites** to bookmark a product for later. Select it again to remove the bookmark. Favorites are stored in the current browser and do not synchronise across devices.

## Understand lifecycle and certification

Lifecycle status describes where a Data Product stands in its development and ongoing management.

| Status        | Business meaning                                                                           |
| ------------- | ------------------------------------------------------------------------------------------ |
| **Ideation**  | The product idea has been identified and validated. This is the default for a new product. |
| **Design**    | Requirements, ownership, purpose and design have been defined.                             |
| **Build**     | The product is being developed, tested and documented.                                     |
| **Published** | The product is described as available and consumable.                                      |
| **Contained** | The product is being phased out while access and dependencies are managed.                 |
| **Retired**   | The product is described as decommissioned and no longer available.                        |

Saving a Data Product as **Published** requires at least one linked Data Asset and ownership acknowledgment by the assigned Data Product Owner through **My tasks** (self-assignment is acknowledged automatically). Save new products in another status first, then link Assets and resolve ownership before publishing. If either requirement is missing, saving is blocked and a warning explains what needs to be resolved.

These statuses communicate lifecycle intent. Changing status does not automatically hide a catalogue entry, grant or revoke technical access, or enforce a sequence of lifecycle approvals. Confirm availability with the owner when considering a product that is being built or phased out.

**Certified** and **Not certified** are separate from lifecycle status. Only administrators can change certification. The application records this designation but does not provide an automated certification assessment or a product quality score. Certification does not approve every possible use; explain your intended use through a [Data Use Contract](#request-use-of-a-data-product).

## Request use of a Data Product

A [Data Use Contract](data-use-contracts.md) governs one [Use Case](use-cases.md)'s use of one or more Data Products. It records the purpose, business justification, requested dates and each included product owner's decision.

1. On the product detail page, select **Request access**. The product is preselected in the request form.
2. Select exactly one **Use Case**. Check that it describes the business outcome you are supporting.
3. Confirm the selected Data Product and add other products if required. Preselected choices can be changed.
4. Enter a **purpose** and **justification**. Explain what you intend to do and why the data is needed.
5. Set the required start date and, if applicable, an end date. The end date cannot precede the start date.
6. Review and submit the request. The confirmation shows the saved request and approval progress.
7. Open **My requests** to follow its status.

Each product has a separate owner approval. The owner assigned when the request was submitted remains responsible for that approval even if the product's owner later changes.

| Contract status | What it means                                                                                                        |
| --------------- | -------------------------------------------------------------------------------------------------------------------- |
| **Pending**     | At least one product approval is still pending and none has been rejected. The underlying status is called Proposed. |
| **Approved**    | Every included product has been approved.                                                                            |
| **Rejected**    | At least one included product has been rejected.                                                                     |
| **Implemented** | A separate lifecycle state recording implementation; owner approval alone does not set this state.                   |

Submitting or approving a contract does not itself provision access in the source platform. Coordinate the practical arrangements with the responsible owner.

### Review a request as a product owner

Open **My tasks** to see pending product approvals assigned to you. See the [contract review guide](data-use-contracts.md#review-requests-as-a-data-product-owner) for the full process. One contract containing several products can generate separate tasks for different owners.

Review the product, Use Case, purpose and justification before choosing **Approve** or **Reject**. Confirm your decision in the dialog. An approval comment is optional; rejection requires a reason. Completed decisions cannot be overwritten. An administrator can explicitly override a pending approval with a recorded reason.

Owning one product in a request does not grant authority to decide for the other products. A rejection makes the contract Rejected, even if other owners still have pending decisions.

## Create or edit a Data Product

The Create form is one continuous surface: creation-choice cards, Data assets,
then Basic information and the remaining product fields. Section numbers are
visual labels, not wizard navigation. The pending asset panel keeps the existing
blue Table glyph and displays the linking reminder below the list. Cards and short
fields stack on narrow screens and the Create form uses the full width.

Administrators and people with an active Data Steward, Lead Data Steward or Data Domain Owner responsibility in the product's exact domain can create and edit it. Responsibility in a parent domain does not automatically extend to its child domains. Product ownership alone does not grant editing rights.

1. Open **Data products** and select **Create data product**, or use **Edit** on an existing product's catalogue row.
2. Complete the product details below. For **New independent data product**, optionally
   use **Add data assets** to find, review and select tables.
   The pending selection is linked only when creation succeeds; it remains available
   when switching back from the new-major creation mode.
3. Select **Create data product** or **Save changes**.
4. For a saved product, maintain its [asset links](#link-and-remove-data-assets) and [business context](#maintain-business-context).

| Information              | What to provide                                                                                                                                                                           |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Name**                 | A clear, recognisable business name.                                                                                                                                                      |
| **Data domain**          | The existing domain accountable for the product. Moving a product requires editing authority in both its current and destination domains.                                                 |
| **Definition**           | What the collection contains, its purpose and relevant boundaries. Use language a prospective consumer can understand.                                                                    |
| **Data product type**    | Source-system aligned, subject-oriented or use case-specific.                                                                                                                             |
| **Update frequency**     | Real-time, hourly, daily, weekly, monthly or one-off extract.                                                                                                                             |
| **Data product owner**   | An existing application user who is responsible for the product. Non-administrators can assign only themselves when creating a product; only administrators can transfer ownership later. |
| **Certification status** | Certified or Not certified. Administrators control this field; other editors create uncertified products and preserve existing certification.                                             |

New products start in Ideation. Use **Lifecycle status** to record the appropriate stage. The current form preserves the product icon without offering a control to change it. **Last updated** is maintained automatically when the product is saved and cannot be entered manually.

For published Products, metadata-only edits (such as name, definition or update
frequency) do not run schema compatibility validation. This applies to steward UI
saves and engineer API publications, including Products with incomplete historical
schema evidence or current schema drift. The new release retains the previous
schema baseline and explicitly reports that schema compatibility was not assessed.
Changing ports, physical Asset bindings or schema assertions still uses the full
interface validation workflow. Editing metadata does not certify or repair the
physical schema; permissions, ownership acknowledgement, version progression and
concurrency checks still apply.

![Earlier Data Product editor with product details beside an asset finder.](screenshots/edit-data-product.png)

_Earlier editor screenshot: Details now shows a compact Data assets summary instead of the asset finder. Certification controls depend on your permissions._

### Link and remove data assets

For help interpreting technical objects, see [Data Assets](data-assets.md). Their origins and discovery history are explained in [Source Systems](source-systems.md).

After creating the product, open its editor. **Details** shows the linked asset count;
select **Manage data assets** to switch to **Data assets** without saving or discarding
metadata edits. Tabs retain the editor's existing local state: refreshing returns to
Details. Search, linking, removal and publication output management are available only
on **Data assets**. The tab initially shows a compact linked-assets table, not a
permanent finder. Source names come from the catalogue; the membership API does
not supply an “Added in” release, so the table does not invent one.

1. Choose **Add data assets** to open the selection dialog. **All domain sources**
   lists the registered Source Systems represented by tables in the selected Data
   Domain. Use search, source, type and **Available only** together to narrow the
   results. Both Find assets and Review selection show the Source System, table
   name and physical path when available.
2. Find **Table** assets using search and source-system filters. Only tables can
   be newly linked as outputs. Existing non-table memberships can be retained.
3. Continue to **Review selection**. Remove unwanted selections or go Back;
   neither operation changes existing memberships.
4. **Provide motivation** (up to 500 characters), then choose **Add assets**.
   Cancelling or pressing Escape before completion makes no membership changes.
5. From **Assets added**, choose **Add more assets** or **Go to publish**.
   The latter opens the existing validate, confirm and publish workflow.

Assets may be shared by major entries in the same Data Product Family, but not by
unrelated families. The server determines availability. Archived assets cannot be
newly linked. Never-published products can remove links where the server permits it.
Published memberships appear **Pinned** and read-only, including when Data Use Contracts may depend
on them; additions appear **Pending** until a validated release succeeds. A new major can propose a different
subset without changing its predecessor.

Linking a table does not automatically link its columns or other child assets. Select the objects that belong in the product explicitly. Removing a link leaves the technical asset in the catalogue.

Never-published Products keep their existing semantics: completing **Add assets**
links the selected assets, and an authorized removal requires confirmation.
If a batch fails partway, successful links remain visible and retry adds only
the remaining assets; an error is not presented as a completed batch.
**Cancel** on the editor does not undo completed draft links/removals.

The global **Save changes** action remains in the header and continues to save
ordinary Product metadata through the existing API. Switching tabs and staging
assets retain unsaved form fields. If asset changes still await publication,
saving metadata keeps the editor open with an explicit reminder rather than
discarding the pending selection. Publishing does not silently save other
steward metadata. Motivation is carried into the immutable release declaration
as `assetChangeMotivation`, independently of the Product description; no new
database column is required.

### Maintain business context

Link [Business Terms](business-terms.md) so consumers can understand the product using agreed definitions. One term may support several Data Products.

![Business context showing a Business Term finder and the terms linked to a Data Product.](screenshots/edit-data-product-business-context.png)

_Screenshot of Business context in the Data Product editor. Available terms and counts depend on catalogue contents and your permissions; changes to term links follow the publication rules below._

1. Open **Business context** in the product editor.
2. Search for a term. Filter by glossary, status or owner where useful.
3. Choose **Link** for a relevant published term you are authorised to maintain.
4. Review the linked terms. Remove an inappropriate association, or cancel an unlink proposal if needed.
5. Arrange review and publication of the Business Term's working revision.

Managing a term link requires responsibility in the term's glossary domain, or administrator access. Being able to edit the product does not automatically grant that authority for a term in another domain.

Additions and removals are proposals within the Business Term's working revision. They become effective when that revision is published; discarding the revision discards its proposals. Lead Data Stewards, Data Domain Owners and administrators have publication authority in the applicable domain. Saving product details does not publish the term revision.

A product's link to a Use Case describes business relevance. A [Data Use Contract](#request-use-of-a-data-product) separately governs a specific intended use; a discovery relationship is not approval to use the data.

## Current scope and common questions

Use the [Tags card](tags.md) to discover related content, [Comments](comments.md)
to discuss the product and its intended uses, and the
[Classification card](classifications.md#read-an-entitys-classification-card) to
understand direct and inherited confidentiality. These have separate permissions
and do not change lifecycle status, certification or contract approval.

| Situation                                        | What to do                                                                                                                           |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| I am the named product owner but cannot edit it. | Ask an administrator to check your responsibility in the product's own domain. Owner assignment and editing permission are separate. |
| I cannot change certification.                   | Ask an administrator to review the certification designation.                                                                        |
| An asset cannot be linked.                       | Check whether it is archived or already belongs to another Data Product.                                                             |
| A new Business Term link is not effective yet.   | Check the term's working revision and arrange publication with an authorised reviewer.                                               |
| I cannot see an expected contract.               | All signed-in users can read contracts; check filters, pagination and whether the contract includes this product.                    |
| A product or its assets fail to load.            | Use Retry where offered. A loading error does not mean the product has no linked assets.                                             |
| An editor tab says it is not available yet.      | Quality, Lineage, Usage, Access & governance and Related content are currently placeholders in the product editor.                   |

Product deletion is restricted to administrators. Treat [Contained and Retired](#understand-lifecycle-and-certification) as lifecycle information when discussing a product's withdrawal; those labels do not themselves remove access.

Return to the [Marketplace guide](README.md), or consult the [domain glossary](../GLOSSARY.md) for detailed definitions and governance rules.
