# Data Domains

[Marketplace guide](README.md) → Data Domains

A Data Domain groups data that shares a business meaning or purpose, such as Customer or Finance. It provides a business context for discovering [Data Products](data-products.md), understanding [Business Terms](business-terms.md) and finding the people responsible for data management.

A domain can contain several [Business Glossaries](glossaries.md), each organising a particular vocabulary.

A domain identifies a business area of responsibility. A [Source System](source-systems.md) identifies a technical platform, and a [Data Asset](data-assets.md) describes a technical object. These concepts serve different purposes even when they relate to the same information.

## Find a domain

1. Open **Domains** from the marketplace navigation.
2. Search by domain name or description.
3. Sort by **Name (A-Z)** or **Name (Z-A)**. Use **Reset** to clear the search and restore the default order.
4. Select a domain card to open its details.

All signed-in users can browse domains. In public access mode, anonymous guests can
browse publicly discoverable domains, their publicly visible subdomains and their
owner and steward contacts. The **Sub domains** and **Stewards** sections are
read-only for anonymous guests; adding, editing and removing records still
requires the relevant signed-in permissions. Hidden domains and parent links
remain undisclosed.

Cards show the recorded description and available content counts. A count that cannot be loaded is omitted rather than presented as zero.

The Domains overview shows only top-level domains (those without a parent).
Its search, quality filters and counts use that same scope. Open a parent domain
and follow its **Subdomains** links to browse child domains. Management listings
and domain selectors continue to include the full hierarchy.

The overview requests `root_only=true` on the domain listing and domain quality
overview APIs, including their public counterparts. Other callers retain the
existing all-domain behavior when this optional filter is omitted.

Each card shows a Data Quality bar, the assessed percentage, a status pill and the
number of assets assessed. **Not assessed** uses a grey bar without a percentage;
**Unavailable** indicates that quality information could not be loaded. Assessment
counts move below the quality row on narrow cards. Data products, Use cases and
Business terms counts appear in aligned columns below the divider.

## Understand the domain detail page

![Customer domain detail page showing its description, owner, content counts, Data Products, Business Terms and stewards.](screenshots/data-domain-details.png)

_Screenshot of the Customer domain in the running development application, captured at a desktop viewport of 1536 × 1024 in the light theme. The demonstration catalogue shows two Data Products, 20 Business Terms and five stewardship assignments. Names, counts and available actions depend on your environment and permissions._

Start with the domain description and owner, then use the sections below to explore its content.

Below **About this domain**, **Subdomains** shows the actual child-domain count
and compact linked tiles with the generic Data Domain icon, Data Product total
and Business Term total. The grid uses four columns on desktop, two on tablet
and one on mobile. Counts use catalogue product facets and readable glossary
term totals; unavailable counts have an explicit retry state, not a false zero.
An empty panel explains when no children have been added.

Hover over a subdomain tile or focus it with a keyboard to preview its description,
Data Product, Use Case and Business Term counts, and its existing Data Quality
score, status and Asset assessment coverage. The preview prefers space above the
tile, flips or shifts when needed, and stays open while you move into it. Press
Escape to dismiss it. Tab reaches **View details**; both that link and the tile
open the same domain detail page. Touch users retain direct single-tap navigation.
Preview-only information is loaded on demand and cached while the panel remains
mounted. Loading, unavailable and not-assessed values remain distinct from zero.

The panel shows all direct children, so there is no separate **View all
subdomains** link. A child's **Domain information** sidebar links back to its
**Parent domain**. These links do not change the direct-only scope of products,
terms or counts.

| Section            | What to use it for                                                                                                                                                                  |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Overview**       | Read the domain's scope, review content counts and preview products, terms and stewards. The sidebar repeats the domain's identifying information and provides related links.       |
| **Sub domains**    | Browse only this domain's direct children. Administrators and the parent domain's Owner can add, edit and delete child domain records here.                                          |
| **Data products**  | Review the products assigned directly to this domain and search their names and definitions.                                                                                        |
| **Business terms** | Explore terms from glossaries belonging to the domain. Search by name or definition and select a term to read its details.                                                          |
| **Stewards**       | Find the domain owner and stewardship assignments. Search people, filter by role and review further results using pagination. Authorised users can manage steward assignments here. |
| **Activity**       | Review your recent marketplace interactions with this domain. This is a personal activity view, not a complete record of governance changes.                                        |

Select a content-count card or **View all** to switch to the relevant section. Overview previews the latest products, a selection of terms and a selection of stewards; it does not show every record.

In the current domain page, product entries show their names and definitions without opening a product detail page. Use the main **Data Products** catalogue to find and open the product. Business Term and person links do open their respective detail pages.

The detail page currently has no dedicated Use Cases section. To explore scenarios in the same business area, use the **Domain** filter in [Use Cases](use-cases.md#find-and-review-a-use-case).

## Interpret the content counts

Domain content counts help you explore the catalogue. They are not quality scores, certification totals or evidence that data access has been approved.

- **Data products** counts products assigned directly to the domain, across their lifecycle stages. See [product lifecycle and certification](data-products.md#understand-lifecycle-and-certification).
- **Business terms** counts the terms returned from the domain's glossaries for your session. An authorised editor may see draft terms; a count is not a count of published definitions alone.
- **Stewards** counts stewardship assignments and excludes the separately displayed domain owner. The Stewards table includes that owner, so its number of people or role rows can differ from the summary count.

These counts describe the content loaded for this domain; they are not a roll-up of every child domain. A missing tab or unavailable-content message can indicate a loading problem. Use Retry where offered rather than treating unavailable content as an empty catalogue.

## Understand responsibilities

The [Roles and Responsibilities guide](roles-and-responsibilities.md) compares domain authority with platform roles, named ownership and contract duties.

| Responsibility        | Business purpose and application authority                                                                                                                                                                          |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Data Domain Owner** | Accountable for governance, quality and value delivery within the domain. The domain's Functional owner field records this person. The owner can manage the domain record and its stewardship assignments.          |
| **Lead Data Steward** | Coordinates data management activities for the domain. Can manage its stewardship assignments and has publication authority for Business Terms in the domain.                                                       |
| **Data Steward**      | Supports the definition, quality and proper use of data. Can maintain catalogue content within the assigned domain, but does not gain term-publication or steward-management rights from this responsibility alone. |
| **Administrator**     | Creates domains, manages their records and assignments, and can transfer functional ownership.                                                                                                                      |

Domain responsibilities are separate from the account-wide platform role. A person can be a platform Guest and still be the Data Domain Owner or a steward in particular domains.

Responsibility applies to the exact assigned domain. The parent domain's Owner
can maintain direct child **domain records** through **Sub domains**; this does
not grant management of the child's catalogue content or stewardship, and does
not grant direct management of grandchildren. Likewise, being a product owner,
term owner or technical Data Owner is not a substitute for the relevant domain responsibility.

## Find and manage stewards

![Customer domain Stewards section showing the domain owner, assigned roles, search, role filtering and authorised management controls.](screenshots/data-domain-stewards.png)

_Screenshot of the live Stewards section. The signed-in demonstration user owns this domain, so Add steward and removal controls are available. Other users may have read-only access. No assignments were changed to create this screenshot._

Use **Stewards** to find a contact for a definition, ownership question or data management discussion. Search by name or email and filter by **Domain owner**, **Lead data steward** or **Data steward**. Select a person's name to view their details.

Administrators, the domain's owner and Lead Data Stewards in the domain can add or remove steward assignments:

1. Select **Add steward**.
2. Search for an existing user and select them.
3. Choose **Lead data steward** or **Data steward**.
4. Confirm with **Add steward**, then check the updated list.

To remove an assignment, select **Remove** on its row, review the confirmation and confirm the removal. This removes the responsibility in this domain; it does not delete the person's account.

The domain owner is displayed separately and cannot be added or removed as a steward through these controls. Ask an administrator to transfer functional ownership when accountability changes. The same person can hold distinct stewardship roles, but the same person-and-role assignment cannot be added twice.

## Create or maintain a domain

Administrators open **Manage domains** from their profile menu to reach the management listing. Choose **Create new domain** or an existing row's **Edit** action.

| Information          | What to provide                                                                                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Name**             | A clear business name for the area of responsibility.                                                                                                             |
| **Description**      | The domain's scope, business purpose and useful boundaries. Explain what belongs here so consumers can choose the appropriate domain.                             |
| **Functional owner** | The existing application user accountable for the domain. This is the Data Domain Owner displayed on the consumer detail page.                                    |
| **Parent domain**    | An optional existing domain that places this domain within a broader business grouping. Leave it empty for a top-level domain. A domain cannot be its own parent. |
| **Icon**             | A recognisable visual cue for the domain.                                                                                                                         |

Save the form to create the domain or apply changes. Only administrators can
create top-level domains or transfer existing functional ownership. The domain
owner can update their own domain record; **Manage domains** remains
administrator-only.

### Manage subdomains

Open a domain and select **Sub domains** to browse its direct child domains in
the management table, with search, owner filtering and links to their details.
Other branches and grandchildren are not included. Readers, including anonymous
guests in public access mode, can browse the table for visible domains; only
administrators and that parent domain's Owner
see **Add new subdomain**, **Edit** and **Delete** controls.

**Add new subdomain** reuses the domain form with the current domain fixed as
parent. There is no parent selector or hierarchy lookup in this form. Choose
the child's name, description, icon and functional Owner, then select **Create
subdomain**. Saving or cancelling returns to the same parent's list. Editing
also keeps the parent fixed, and only administrators can change an existing
child's functional Owner. The parent Owner's record-management permission
cannot be used to move another owner's child to a different parent.

Deletion uses the same confirmation, protected-reference checks and descendant
cleanup as administrator domain deletion. Cancelling leaves the child intact.
Deleting a child does not delete the parent or the assigned users.

Parent-domain structure does not automatically move products, glossaries or responsibilities between domains. Review the affected catalogue records and responsibilities explicitly when reorganising business ownership.

### Removing a domain

Domain deletion removes the domain, its descendants and their contained business catalogue content, including glossaries, term history, Data Products, Use Cases and domain responsibilities. User accounts and technical assets are preserved, while links to removed business content are cleared as applicable.

This is a permanent removal, rather than a way to retire an individual product or remove one stewardship assignment. Review the scope and dependencies before using the management listing's Delete action. No deletion is needed to follow this guide.

### International country domains

The authoritative demo definitions create International with eight direct country
domains: Belgium, Czechia, Greece, Hungary, Poland, Romania, Slovakia and Spain.
The normal complete seed creates all eighteen Domains and each country's smaller,
complete portfolio, with its own owner, Lead Data Steward and four Stewards.
International retains its shared content; country Products belong only to their
country, not additionally to their parent. See the
[demo inventory](demo-application-domain-seeds.md#application-domains-and-catalog-rules).
No separate reconciliation phase or installation migration is needed.

For older catalogues that need **hierarchy only**, the existing maintenance command
remains available. It does not populate country demo portfolios. From `server/`,
preview it against the intended database:

```bash
uv run python -m scripts.ensure_international_country_domains --database-name marketplace
```

The database name must exactly match the configured `DB_NAME`. Add `--apply` to
persist the verified changes in one transaction. Re-running is safe: existing
country domains are reused by name (ignoring case and surrounding whitespace),
and their owners, metadata and content remain unchanged. New countries initially
have International's functional owner and an explicit owner responsibility;
stewardship is not inherited.

The command requires exactly one International domain and refuses ambiguous
country names, unexpected existing children, cycles or branches exceeding the
existing three-level limit. It does not delete or detach other domains. It verifies
the exact eight-country child set before committing. No schema or API changes
are required: the existing `parent_domain_id` is returned by domain list/detail APIs.

## Continue your business task

Use the domain to identify the right business context and accountable people, then review the relevant [Data Product](data-products.md) and [Business Terms](business-terms.md). Describe the intended outcome in a [Use Case](use-cases.md), and request a particular use through a [Data Use Contract](data-use-contracts.md).

Domain membership and stewardship do not automatically approve a contract or provision access to source data.

Return to the [Marketplace guide](README.md), or consult the [domain glossary](../GLOSSARY.md) for detailed definitions.

## Domain Data Quality and maturity

Open **Data quality** on a Domain detail page to browse its physical Assets and Checks. Domain membership follows the Source System's direct `data_domain_id`; an enterprise-shared Source System does not contribute its Assets to every Domain. Assets without checks stay in the inventory. Total Assets, monitored Assets and the backend Domain score are separate measures. Domain monitoring requires at least one applicable active check with current assessment evidence, using the canonical current-outcome classification (including errors). Checks without evidence do not make an Asset monitored. This count is provided by the Domain rollup's `monitored_assets`; the main quality overview's existing configured-check count remains unchanged.

The **Assets / Checks** control reuses the main Data Quality inventories. Searches, filters, sorting and pagination run on the server with the Domain scope fixed. Clearing filters keeps that scope. Asset scores open the existing score explanation; check names and **View history** open the existing execution and measurement history dialog. The 30-day Domain chart uses persisted assessment history, while current scores use the existing live quality projection and RAG rules.

The right-hand **Data management maturity** card contains three indicators:

| Indicator                        | Numerator                                                                                                                                          | Denominator                                                   |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| Data product reuse               | Products associated with at least two distinct Use Cases through `data_product_use_case`                                                           | All products directly assigned to the Domain                  |
| CDE quality coverage             | Readable CDE designations with at least one active direct Asset check through the established published Business Term → Data Product → Asset links | All readable CDE designations directly assigned to the Domain |
| Use cases without business value | Use Cases without any linked Business Value meeting the existing qualitative/quantitative completeness policy                                      | All Use Cases directly assigned to the Domain                 |

These Domain indicators include all lifecycles in their denominators, as distinct from the enterprise dashboard's eligibility policies. CDE coverage reuses the existing current, non-archived Term, published relationship/product and eligible Asset rules. Only Assets belonging directly to this Domain can establish coverage. A check's existence establishes coverage without requiring a result; its outcome measures quality separately. CDEs, check paths and consumers cannot multiply the counts. The CDE model has one Business Term per designation, which can lead to several products and Assets.

Percentages are computed on the server and rounded half-up to one decimal place. A zero denominator returns `null`, displayed as **Not applicable — no eligible entities**, without a progress bar. This state stacks the message and population description across the full indicator width so both remain inside the card. The shared maturity attention configuration uses higher-is-better thresholds of 90%/70% for reuse, and 95%/80% for CDE coverage (the inverse of the existing 5%/20% coverage-gap policy). Missing Business Value retains the existing lower-is-better 5%/20% policy. These attention policies do not change Data Quality scoring or RAG.

Click an indicator to open a bounded, paginated list of its numerator records. The summary and records apply the same SQL predicates and private Glossary visibility rules. Enabled signed-in catalogue readers can read these Domain-local indicators; anonymous visitors receive a sign-in message. **View full maturity assessment** links to `#data-management-maturity?domains=<id>` and preserves that experience's existing authorization gate.

The quality APIs remain `/api/data-quality/overview`, `/api/data-quality/domains/overview`, `/api/data-quality/trend`, `/api/data-quality/checks`, check trends/results and Asset score details. The check inventory response adds an optional `score` from the authoritative current-outcome scoring map; stale, archived or unevaluated evidence never acquires a score from Vue.

New signed-in endpoints are:

- `GET /api/domains/{domain_id}/maturity-summary`
- `GET /api/domains/{domain_id}/maturity/{key}/records?offset=0&limit=25`, with keys `product_reuse`, `cde_coverage` and `missing_business_value`, and a maximum limit of 100.

No schema migration or new persistence model is needed. Generated TypeScript contracts use the existing OpenAPI generator. See the [Domain quality design reference](design/data-domains-dashboard-with-quality-indicators-reference.png) for the intended layout.
