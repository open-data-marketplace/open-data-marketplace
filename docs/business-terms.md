# Business Terms

## AI-assisted bulk creation

In a Glossary's **Business terms** Actions menu, choose **Add multiple terms (AI)**.
In a Business layer Collection's **Objects & attributes** Actions menu, choose
**Add objects & attributes (AI)**. Both use the same source-text, analysis,
review and selection workflow, proposing up to 25 items total.

Collection proposals include a **Type** column identifying each **Business Object**
(a real-world business entity, such as Insurance Policy) or **Business Attribute**
(a characteristic, such as Policy effective date). Generation uses these definitions,
the Collection and Data Domain context, and existing items with their kinds.
Only explicitly selected items are created, as drafts with their proposed kinds;
no relationships, logical representations or physical mappings are generated.
Duplicates across all kinds in the container are checked again before atomic creation.

The existing `POST /glossaries/{id}/business-terms/ai-suggestions` accepts optional
`scope: "business_layer"` for typed Object/Attribute proposals; its default remains
`"glossary"`. Selected entries sent to `POST /glossaries/{id}/business-terms/bulk`
include `kind`, which defaults to `business_term` for existing callers.

The create and edit forms offer **Suggest with AI** beside Definition. Enter a term
name and select a glossary first. The browser sends the term name, the selected
glossary's data domain name and description, and the glossary ID to
`POST /business-terms/suggest-definition`. Only users allowed to maintain terms in
that glossary's domain may request a suggestion. A successful response fills only
Definition; review and edit the wording before saving through the normal workflow.
Failures retain the existing definition and allow retry.

The endpoint uses the same environment-selected [generation provider](agentic-chat.md#configuration-and-service-checks)
as chat, with `MARKETPLACE_AGENT_ENABLED` and `MARKETPLACE_AGENT_TIMEOUT_SECONDS`.
It makes a bounded generation call with provider storage disabled and no
catalogue tools. No Business term or revision is saved by this endpoint. Missing
configuration returns 503, provider failures return sanitized 502/503 errors, and
timeouts return 504. Invalid inputs return 422; unauthenticated requests return
401, unauthorized authors return 403, and unreadable glossaries return 404.

[Marketplace guide](README.md) → Business Terms

A Business Term defines a concept, process, object or rule in language that people across the organisation can understand. Terms belong to a [business glossary](glossaries.md), which connects them to a [Data Domain](data-domains.md). A shared definition helps people interpret [Data Products](data-products.md) and describe [Use Cases](use-cases.md) consistently.

For example, agreeing what counts as a customer helps prevent two teams from drawing different conclusions from the same customer information. This is an example of the value of a definition, rather than a prescribed definition for your organisation.

## Find and understand a term

1. Open **Business Terms** to browse terms in public glossaries across Data Domains, or search the marketplace for a specific business concept.
2. For a glossary-specific view, open **Glossaries**, choose the relevant glossary and search its terms, use the alphabetical navigation or filter by status and owner.
3. Select a term to read its **Overview**.
4. Review its definition, glossary, owner, published version and any additional properties.
5. Open **Relationships** to understand how it connects to other concepts.

All signed-in users, including Guests without domain responsibilities or ownership, can find and read draft Business Terms in a glossary they are allowed to read. A never-published term appears with **Draft** status in glossary browsing and marketplace keyword search, and its detail page shows its draft name and definition. Publication is not a prerequisite for this access. Do not treat draft wording as an agreed definition.

The **Business Terms** overview is read-only and shows terms from public glossaries only. Use its Data Domain and glossary filters to narrow the catalogue; private glossaries remain available only through their established access-controlled views.

A Data Domain's **Business terms** tab reuses the same alphabetical table,
search, glossary/status/tag/CDE filters, and 20-term pagination inside the Domain
page. Its Domain scope cannot be cleared or changed. It retains the Domain's
existing readable glossary scope, including private glossaries the reader is
authorized to access and Business Objects/Attributes already included there.
The standalone overview remains public-only.

In the left filter panel, set **Critical Data Element** to **Has CDE designation**
to show only terms linked to a readable CDE, regardless of its scope or lifecycle
status. This combines with the other filters. **All designations** removes this
restriction, and **Reset** clears all filters. The control is disabled until CDE
relationships load; if loading fails, use **Retry designations**.

Ordinary terms show the Business Term book icon. Terms linked to a readable Critical
Data Element show the shield-check icon in the CDE theme color instead, regardless
of designation scope or lifecycle status. Relationship lookup failures show the
overview's retry state rather than incorrectly identifying terms as ordinary terms.

Its compact header and breadcrumb top spacing match Glossaries, Data Products and Use Cases across viewport sizes and themes.

The term **Overview** and **Relationships** pages share compact green Business layer
headers, integrated breadcrumbs and the standard entity icon size. Definition
cards, contextual information, relationship navigation and authorized actions
retain their existing behavior; editing forms remain separate.
The Collection or glossary name stays in the breadcrumb rather than repeating
below the title. Status badges sit below the title with their own spacing, and
hero actions align to the upper-right on wide screens and the right edge on narrow screens.

The shared detail hero uses the green Business layer theme for Business Terms,
Business Objects and Business Attributes. Object and Attribute editors are green;
the separate native Business Term editor retains its existing purple theme.
Section navigation sits above the content columns, keeping the information
sidebar aligned with the main content cards.

For a term that already has a published revision, the term detail page and keyword search continue to show that published name and definition while an editor prepares a new working draft. Access to the separate working-revision editor and unpublished revision history still requires maintenance permission. Private glossaries and all their Business Terms are visible only to the Glossary Owner, administrators, or users assigned Steward, Lead Data Steward or Data Domain Owner in the glossary's exact domain. Responsibility in another or parent domain and Business Term ownership alone grant no private-glossary read access. Reading a draft does not grant permission to edit or publish it.

The [published relationship graph](glossaries.md#explore-the-graph-of-business-terms) and [semantic index](semantic-indexing.md#what-is-indexed) have separate publication-based inclusion rules for every role. Use glossary browsing or marketplace keyword search to find draft concepts; their absence from those published views does not mean that Guests are forbidden to read them.

**Revision history** records earlier revisions and their states. Use it to understand how the definition has developed. **Archived** is a separate indicator: an archived term retains its history but must be restored before further maintenance.

### Authoritative Business Term overview

A native **Business Term** (not an imported reference) has a single Definition,
followed by two-column **Details**: Collection, Data Domain, business owner, type,
parent term and explicitly related Terms. Details stack on small screens.
**Revision history** starts collapsed. Existing Properties and comments remain
available; the native overview's **Relationships** disclosure retains inline
relationship management without expanding a large assertion table by default.
The sidebar contains **Term information**
(including status and published version), **Tags**, **Usage** and **Related content**.
The existing Relationships page is the full relationship destination; native Terms
do not gain unsupported Data Explorer, Graph or History routes.

Detail GET responses add optional read-only `overview` metadata, including a
four-Term alphabetical preview, its total and all four Usage counts. Both
authenticated and public detail reads use the existing visibility rules.
Counts describe distinct, explicitly associated neighbours, not inferred matches,
hierarchy descendants or synonym matches:

- Business Object and Attribute counts include published, readable relationships
  in either direction and exclude archived or unpublished endpoints. Draft and
  retired assertions do not count, even for managers; a pending retirement remains
  effective until published.
- Data Product counts include published memberships to published Products only.
- Use Case counts include direct associations in all lifecycle states, consistent
  with existing Use Case discovery; they do not traverse Data Products.
- Archived Terms have no effective usage. Missing overview metadata is reported as
  unavailable, never substituted with fabricated zero counts.

The enrichment uses three bounded queries, with no request per neighbour.
Non-native concepts and list/mutation responses leave `overview` null; after
archive or restore the native page reloads the detail contract.

There are no dedicated synonym, steward, additional-information, business-context
or example fields in the current Term model. These sections are deliberately
omitted rather than inferred from arbitrary Properties or shown as editable
placeholders. Existing owner, tag, publication and authorization rules are unchanged.

## Collection origins

The Collection's **Objects & attributes** table distinguishes **Local** concepts
from **Imported** virtual references. Imported uses a light-blue badge with an
external-link icon, matching the Published badge's height and pill shape.
Hover, focus or activate it to see the original item, type, source Collection,
Data Domain and owner. Escape dismisses the card and restores badge focus.
The source links open the authoritative concept or Collection; selecting the row
still opens the Collection-local reference.

On an imported Object or Attribute, **Add local definition** or **Edit local
definition** in the Definition panel opens the shared editor with only
**Definition** editable. Other fields, properties, Logical
Model mappings and relationship editing are disabled in this editor; native
concept editors retain their existing fields and revision workflow. **Save changes**
stores a Collection-local definition immediately on that reference, without
changing or publishing the original, other references, or local relationship
review packages. Until a local definition is saved, the reference inherits the
original definition. Later original changes still update inherited metadata but
do not overwrite the local definition.

Every reference's Overview **Definition** card shows **Original definition
(authoritative)** and **Local definition (domain-specific)** side by side,
stacking on narrow screens. The original's green panel identifies the source
Collection, Data Domain, business owner and published version. The local
informational panel identifies its Collection, Data Domain and **Collection
owner**: references have no separate business owner or semantic publication.
Local definitions add context, not replacement authoritative meaning. Null,
empty or whitespace-only local definitions show an empty state without repeating
the original wording. Native concepts keep one clean Definition card.

The **Imported reference** header badge explains provenance. Reference Actions
offer **View original item**, authorized **Remove from this collection**, and
**Report an issue**; they never offer generic Edit, Archive or Create virtual
reference actions. Removal uses a confirmation and the existing ETag/dependency
guards, leaving relationships, mappings and retained history protected. The
Reference information sidebar shows both identities and authorized original
links before the kind-specific information, Tags and Collection information.
Local relationship and Logical Model management retain their existing authorized
components. Collapsible reference revision history describes only local review
packages and explicitly notes that local definitions are not versioned.

The read contract keeps `definition` as the existing compatibility projection:
saved local wording when present, otherwise the served original. Explicit
`original_definition` always carries a reference's served source meaning;
`reference_definition` carries only its nullable local context. Neither value
is used to label local context as authoritative. Detail GET responses additionally
include `authoritative_concept` (original ID/name/definition, Collection, Data
Domain, business owner, status and nullable published version) and `local_context`
(local Collection, Data Domain, Collection owner). These detail-only enrichments
use a bounded joined context read plus owner lookup, not per-field or hover
requests. Native records return null for both enrichment objects.
Source readability remains mandatory, and anonymous responses use published
original wording rather than pending drafts. No local semantic version or owner
is fabricated, and no new schema migration is needed for these read fields.

The definition-only API is `PATCH /business-terms/{id}/reference`, with
`{"definition": "Local explanation"}` and the reference's `If-Match` ETag.
Extra fields and blank or over-budget definitions return 422, missing/stale ETags
return 428/412, and archived sources cannot be edited (409). Saving requires
maintenance and contribution permission in the local Collection and continued
read access to the original; it does not require permission to edit the original.
The catalogue baseline includes nullable `reference_definition`; baseline
downgrades refuse to discard retained business data, including saved overrides.

Use the **Origin** checkboxes alongside Type, Status, search and owner filters.
Selecting neither or both origins includes both. Origin counts retain the other
active filters but ignore Origin itself, and describe all matching records rather
than just the visible page. Reset clears the filters.

Collection browsing uses `GET /business-terms?glossary_id={id}&paged=true`
(or `/public/business-terms` for anonymous visitors). It returns `items`, `total`,
`origin_counts`, `used_in_counts`, `kind_counts`, `status_counts`, `owners` and `letters`, with
server-side filtering, sorting and pagination. Repeated `origin`, `kinds` and
`statuses` parameters support combined selections; `q`, `owner_id`, `letter` and
`sort=name-asc|name-desc` further narrow the page. Imported items retain their
local `id`, expose `referenced_business_concept_id` separately and include
batched `origin` metadata. Public browsing retains published-only visibility,
and private authoritative Collections remain protected. Calls without `paged`
retain the existing array response.

### Used in other Collections

The **Used in** column shows where a native Business Object or Business Attribute
has been imported as a virtual reference. Its light-blue badge shows the number
of distinct, readable target Collections. Hover, focus or activate the badge for
an alphabetical list of links; long lists scroll without dropping targets.
The card supports the same keyboard, Escape and focus-return behavior as Origin.
Unused native concepts and imported-origin rows show a quiet dash.

The **Used in other collections** filters have deliberately separate semantics:

- **Imported into others** selects native concepts with at least one readable target.
- **Not imported** selects native concepts with no readable targets.
- Imported-origin rows match neither option, even when both are selected.
  Clearing both includes all origins again.

These filters combine with Origin, search, Type, Status, owner and pagination.
Their counts retain all other filters, including Origin, but ignore their own
selection. Origin counts likewise retain Used-in selections while ignoring Origin.
Reset clears both sections.

Paged requests accept repeated `used_in_other_collections=true|false` parameters.
Each item includes `virtual_reference_usage` with `collection_count` and
lightweight `collections: [{id, name}]` summaries. Counts and names use exactly
the same existing Collection visibility policy: inaccessible targets are omitted
from both, without a restricted remainder. Public requests additionally retain
published-only concept visibility. Non-paged and detail responses leave this
optional enrichment `null`, rather than falsely reporting zero unqueried usage.

Usage includes only current, non-archived authoritative concepts and their
existing references in other Collections. Archive state is authoritative, so
archiving a concept makes its references ineffective together; there is no
independently archived local reference. Removing a reference removes that usage.
Collections have public/private visibility rather than a separate archive state,
and restrictive foreign keys prevent dangling target links. Logical mappings,
Product links and relationships do not contribute to these counts.

The list query aggregates distinct authorized targets and fetches their summaries
once for all native items on the page. It returns the complete lightweight list
for normal-scale use, avoiding hover-time requests; it does not truncate silently.

## Create a virtual reference

On a native Business Object or Business Attribute detail page, open **Actions**
and choose **Create virtual reference**. Search eligible target Glossaries by
name, select one, and choose **Import**. The green Business layer dialog shows
the source concept and Glossary; its confirmation links to the new local record.
Cancel or Escape closes the dialog and returns focus to Actions, except while
an import is being saved.

The action is absent for ordinary Business Terms, imported references, archived
concepts, disabled users, and when no eligible destinations remain. Creating one
reference does not prevent reuse in other eligible Glossaries.

Destinations require administrator access or Steward, Lead Data Steward or
Data Domain Owner responsibility in the exact destination Data Domain. Glossary
ownership alone does not grant import authority. The source must be readable;
editing it is not required. Destination contribution settings also apply,
including Catalogue foundation when converting an ordinary Glossary into a
Collection. The source Glossary and destinations already referencing this
authoritative concept are excluded. Glossaries have no separate archive flag.

`GET /business-terms/{id}/reference-availability` returns
`{can_create_virtual_reference: boolean}` using a bounded existence query.
`GET /business-terms/{id}/reference-targets` returns `{items, total}` and accepts
`search` (case-insensitive literal name matching, up to 255 characters), `offset`
and `limit` (1–100, default 20). Each item contains `id`, `name`, `domain_id`,
`domain_name`, `owner_id`, `owner_name`, and `visibility` (`public` or `private`).
Ordering is case-insensitive Glossary name, then ID. Both routes require sign-in.
The dialog requests seven destinations per page and debounces search by 250 ms.

Import reuses `POST /glossaries/{id}/business-references`, described below. The
server rechecks all permissions and eligibility at submission. A 403, 404 or 409
keeps the dialog open, explains the failure, clears selection and refreshes the
eligible destinations. Other errors retain selection for retry. Database
uniqueness remains the final defense against concurrent duplicate imports.

## Imported Business Objects and Business Attributes (storage contract)

Collections can reuse an existing Business Object or Business Attribute through
a thin local reference: **shared meaning, local implementation**. Ordinary
Business Terms are not importable. **Virtual reference** is the UI name for
an imported business concept reference.

The existing model uses one `business_term` table for all three kinds, stable
term IDs for relationships and Logical Model mappings, and immutable semantic
revisions for native definitions. References reuse that identity model rather
than introducing separate Object/Attribute tables or a synchronization process.

### Identity, storage and reads

`business_term.referenced_business_concept_id` is nullable. Native records keep
their existing content and behavior. Imported rows have their own `id`,
`glossary_id`, `kind`, concurrency token and timestamps, but their stored name,
definition, owner, status, archive flag and semantic version are NULL. Effective
reads and SQL filters resolve those fields from the authoritative row.

Full and compact term responses distinguish references with `is_imported`,
`referenced_business_concept_id` and `source_collection: {id, name}`. Primary
`id` and `glossary_id` always identify the local reference and Collection.
These additive OpenAPI fields leave future clients able to navigate to the
authority without replacing local relationship or mapping endpoints.

For example, AMLR's Personal ID can be imported separately into Insurance and
Life. Both references resolve AMLR's meaning; each retains independent local
relationships and Logical Attribute mappings. Importing copies no children,
relationships, mappings, properties or semantic revisions.

### Operations and validation

| Operation | Contract |
| --- | --- |
| Import | `POST /glossaries/{id}/business-references`, JSON `{"referenced_business_concept_id": 100}`; returns 201, the local term and its ETag. |
| Read | Existing detail, list, Collection, published-content, relationship and linkage APIs use the local ID. |
| Remove unused reference | `DELETE /business-terms/{id}/reference` with `If-Match`; returns 204. |

Import requires source readability and target Collection maintenance authority,
and observes the target Data Domain's contribution settings. Local relationship
maintenance/publication and logical mappings retain their existing permissions;
importing does not grant source edit authority. Reads require access to both
Collections, including in lists, counts, graph traversal and discovery.

The service normalizes an imported candidate to its authoritative root. The
database rejects persisted chains, cycles, mismatched kinds, same-Collection
references, duplicate imports and copied governed content. A unique constraint
on `(glossary_id, referenced_business_concept_id)` also protects concurrent
writers. The root must be active when imported. References cannot change their
source, kind or Collection, and an authority with imports cannot change kind.
Unknown import-body fields, including independently supplied content or kind,
are rejected.

Inherited content edits and local archive/restore return 422. Duplicate or
dependency conflicts return 409. Reference removal requires the local ETag:
missing returns 428 and stale returns 412. Ordinary non-imported records cannot
be removed through the reference endpoint.

The existing editable Excel workbook contains native definitions only, not
read-only imported references. AI creation and mapping contexts respect source
Collection readability before resolving imported names and definitions.

### Publication, local context and history

Saving a working draft on an already published authority does not change the
import's displayed definition. Publishing that exact source revision immediately
changes effective reads; no update, copy job or local semantic revision is needed.
A never-published authority retains the existing readable-draft behavior.
Ownership and archive state resolve directly from the source.

Local relationships retain local source/target IDs, relationship-type scope and
existing review rules. When a reference owns pending relationship or Product-link
changes, it opens a **context-only review revision** with NULL name/definition
and no semantic properties. Publication applies only those local assertions;
discarding the first such package leaves the imported identity intact.

For an imported response, `published_revision_id` is the authoritative semantic
revision, while `local_published_revision_id` and `working_revision_id` identify
local review packages. `/published` returns authoritative published content.
Local `/revisions` history and comparison summaries mark packages
`is_context_only: true`; their names/definitions are current source display
labels, not historical semantic snapshots or independently editable content.

Archiving the authority preserves references, local relationships, mappings and
history, but existing active-item guards block new maintenance/usages. Published
graphs omit archived concepts. Restore remains a source operation. Database guards
and restrictive foreign keys prevent deleting an authority with references or
deleting a reference used by local hierarchies, mappings, relationships, catalogue
records or retained review history.
Removing an unused reference never deletes its authority.

### Migration and indexing

The catalogue, relationship/index and protection baseline phases include the
nullable reference, restrictive foreign key, index, uniqueness, content-scope
constraints and PostgreSQL reference/review guards. Fresh installation creates
no semantic-content backfill. Complete upgrade and metadata alignment are tested
against PostgreSQL. Baseline reversal refuses retained imports, native records
or context-only history rather than silently dropping their identities.

Keyword readers resolve authoritative meaning with local identity. The semantic
index excludes references as independent embeddings and from embedded related-term
context; the authoritative public, published concept remains the semantic source.
Reference-aware semantic navigation/ranking for local Collections and mappings is
a follow-up, not a duplicate semantic-index document or copied definition.

See the [Business layer Linkage API](business-layer-linkage.md) for the existing
level-preserving Object-to-Entity and Attribute-to-Attribute paths. Those canonical
mapping tables are unchanged.

## Responsibilities

| Activity                                           | Who can perform it                                                                                                                                                                                               |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Find and read draft or published terms             | All signed-in users, including Guests, provided they can read the term's glossary. Public glossaries require neither ownership nor domain responsibility; private glossaries require their specific read rights. |
| Create and edit a term; maintain its relationships | Administrators and people with an active Data Steward, Lead Data Steward or Data Domain Owner responsibility in the glossary's exact domain.                                                                     |
| Publish, archive or restore a term                 | Administrators, and Lead Data Stewards or Data Domain Owners in that domain.                                                                                                                                     |
| Assign ownership when creating a term              | Administrators can select another user. Other creators can assign only themselves.                                                                                                                               |
| Transfer ownership                                 | Administrators.                                                                                                                                                                                                  |

The named Business Term Owner is responsible for the term. Owner assignment alone does not grant editing or publication rights. Responsibility in a parent domain does not automatically extend to child domains.

## Create a Business Term

1. Open the glossary that should contain the concept.
2. Select **Add business term**.
3. Complete the required information below.
4. Add optional properties if they help explain the concept.
5. Create the term as a draft, then arrange review and publication.

| Information             | Business guidance                                                                                                             |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| **Glossary**            | Choose the existing glossary in which the concept belongs. The glossary determines the domain responsible for its governance. |
| **Parent business term** | Optionally place the term beneath another term in the same glossary. A term can have one parent and multiple children.         |
| **Name**                | Use a clear business name that colleagues will recognise.                                                                     |
| **Definition**          | Explain the meaning, scope and relevant boundaries. Avoid defining a term only by repeating its name.                         |
| **Status**              | New terms are created as Draft in the current form. Publication is a separate step.                                           |
| **Business term owner** | Identify the existing application user responsible for the definition. Ownership restrictions apply as described above.       |
| **Properties**          | Optional named values that add useful context. Each property needs a name.                                                    |

![Business Term editor showing a definition, ownership and contextual information.](screenshots/business-term-edit.png)

_Screenshot of the Customer Business Term editor in the running application, including its definition, publication status, owner and revision information._

## Organise terms into a hierarchy

A Business Term may optionally have one parent Business Term. A parent may have
multiple children, and a term can be both a child and a parent, so hierarchies
can span multiple levels. Parent and child must belong to the same Glossary.
Self-parenting and circular hierarchies are not allowed. Removing a parent
relationship leaves the term and its children intact; deleting a parent clears
its direct children's parent links rather than deleting those terms.

In the create or edit form, choose a parent from the searchable **Parent
business term** field. Select a Glossary first; searches are limited to that
Glossary. On edit, the current term is excluded from the choices, and the
server also rejects descendant selections that would create a cycle.

## Revise and publish a definition

1. Open the term and select **Edit** when available.
2. Update its name, definition or properties. The existing term keeps its identity and glossary.
3. Add an optional **Change summary** explaining why the change is needed.
4. Choose **Save as draft** to retain the work for review.
5. An authorised publisher chooses **Published** and **Save changes** to make the working revision effective.

The Status dropdown initially shows the term's current status, **Published** or **Draft**. Editors without publishing permission can still see **Published**, but cannot select it; their changes are saved as a draft even when the term is already published.

The existing published version stays visible to readers until the new revision is published. Publication also applies pending relationship changes and Data Product links belonging to that working revision. Review the whole draft before publishing, rather than checking only the definition.

If the application reports that someone else changed the term, reload it and review the latest content before saving again.

### Compare a revision with the next one

In **Revision history**, hover over or focus an older version to preview a **Revision changes** card that compares it with the next revision you are allowed to see. For example, Version 1 is compared with Version 2 even when Version 3 exists. Click the version, or press Enter or Space, to keep the card open. Close it with the X button, Escape, or a click outside. The card shows changed text and properties, added or removed outgoing Term relationships, and added or removed Data Product links.

The comparison is read from stored revision snapshots through `GET /business-terms/{term_id}/revisions/{revision_id}/comparison`, and never from the term's current values. Readers without maintenance permission compare only published revisions. Unpublished drafts are not disclosed to them and return Not Found. Data Product links are rebuilt from the revision in which each link was introduced or retired. In these cases the card states that link history is unavailable rather than guessing:

* replaced or discarded drafts, whose links were never captured;
* links created before revision tracking existed;
* earlier intervals overwritten when a product was removed and linked again.

An outgoing Term relationship belongs to the revision of its subject. Its recorded introduction and retirement determine when it appears in the comparison. The card labels it using the current predicate and target name, subject to relationship visibility. Product links likewise use current Product names, and links to deleted products are no longer part of the history.

### Discard a working draft

For a previously published term, **Discard working draft** in Relationships removes the whole unpublished revision, including pending definition, property, relationship and product-link changes. Confirm only after checking what will be lost. The published version is preserved.

A never-published term cannot have its only draft discarded; use the authorised archive action if it should no longer be maintained.

## Describe relationships between terms

See [Business Glossaries](glossaries.md#explore-the-graph-of-business-terms) for a real glossary-wide graph and guidance on reading relationship types and direction.

A relationship expresses a directed statement: one term has a named relationship to another term. For example, an organisation might record that a particular kind of customer **is a** customer, or that a component is **part of** a larger concept.

The relationship model stores **contextual criticality** as a non-null
`business_term_relationship.is_critical` boolean, defaulting to `false` for
existing and new relationships. It means the target concept is designated
critical in the source concept's context; it does not create or propagate a
Critical Data Element designation. `false` means not designated critical in
that context, not necessarily assessed as non-critical. The same stored value is
shown in incoming and outgoing views; incoming inverse wording does not reverse
its meaning. The relationship API accepts `is_critical` on create and update
and returns it on reads. Omitted values default to `false` on creation and
preserve the existing value on updates.
The catalogue baseline creates this column and `replaces_relationship_id` in
their final form. The generated active marker permits a replacement draft while
its published original awaits retirement. The relationship phase installs the
restrictive replacement foreign key. Baseline reversal refuses retained
relationship history.

1. Open **Relationships** for a saved term.
2. Select **Add relationship**, choose an available relationship type and select the related term.
3. Review the statement's direction and select **Yes** or **No** under **Critical in this context** (default **No**). **Outgoing** statements start with this concept; **Incoming** statements start with another concept.
4. Save the proposal as a draft.
5. Arrange publication of the source term's working revision, or use **Publish pending changes** if you have publication authority.

Available types depend on the glossary. Optional starter types include **is a**, **part of**, **derived from** and **related to**. A label does not automatically create a reverse statement, and hierarchical relationships must not form cycles.

These controls are shared by Business Terms, Business Objects and Business
Attributes. The latter two use concept/collection wording. Incoming relationships
are read-only here: manage them on their source concept with the required
source permissions.

Use the row's **Actions** menu to **Edit relationship**. Drafts can change
their type, target and criticality. Published statements can change only
criticality: saving proposes a replacement draft without overwriting the
published value. Publication retires the original and activates the replacement
atomically. Removing the replacement draft, cancelling the original's pending
change, or discarding the working revision preserves the original classification.
No reason field is collected; formal CDE justification and approval remain separate.

To withdraw a published statement, select **Retire relationship** from its
**Actions** menu. It stays published until the next working revision is published.
**Cancel pending change** withdraws that proposal (and any replacement draft).
Changes to relationships are saved as drafts when performed; leaving the editor
does not undo them.

The relationship graph shows published connections. Draft and retired relationships, and archived terms, do not appear in that graph.

## Connect meaning to products and business outcomes

- [Data Product Business Term links](data-products.md#maintain-business-context) follow the term's working revision and publication process. Adding or removing a link is a proposal until publication.
- [Use Case Business Term associations](use-cases.md#business-meaning-and-supporting-products) describe the concepts relevant to the business scenario. They do not revise the term's agreed definition.
- A term or relationship does not grant permission to use data. Use a [Data Use Contract](data-use-contracts.md) to request a specific use.

Return to the [Marketplace guide](README.md), or consult the [domain glossary](../GLOSSARY.md) for detailed definitions.
