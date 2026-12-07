# Business Glossaries

[Marketplace guide](README.md) → Business Glossaries

A business glossary is a managed collection of business concepts, their agreed definitions and their relationships. It gives people a shared vocabulary for discussing data, interpreting information and explaining what a business process means.

A glossary is more than a list of names. Its definitions explain individual concepts, while its relationships show how those concepts fit together. For example, a glossary can distinguish a Customer from a Prospect while recording that both are kinds of Party.

Each glossary belongs to a [Data Domain](data-domains.md) and has a named owner. The domain establishes its business area of governance; the glossary organises a particular vocabulary within that area. Several glossaries can belong to the same domain.

## Glossary hierarchy

A glossary may have another glossary as its parent. A glossary cannot be its own parent or be moved beneath one of its descendants. Reparenting operations are serialized against the hierarchy so simultaneous changes cannot create a cycle.

## Find and browse a glossary

The overview uses the same compact header and breadcrumb top spacing as Data Products and Use Cases across viewport sizes and themes.

1. Open **Glossaries** from the marketplace navigation.
2. Search by glossary name, description, domain or owner. Filter by domain or glossary owner where useful.
3. Use alphabetical navigation and pagination to find the relevant collection.
4. Open the glossary to browse its Business Terms.

New Glossaries appear in the overview immediately, even before their first
Business Term is added. The same applies to public browsing for public
Glossaries; private Glossaries retain their existing visibility restrictions.
Empty Business layer Collections remain in the Collections overview, not the
Glossary overview.

![Customer and Party glossary detail page with its business description, ownership and Business Terms catalogue.](screenshots/glossary-details.png)

_Screenshot of Customer & Party in the running development application. The Business Terms section shows actual catalogue records, with filters and links to their definitions. Example content and available actions depend on your permissions._

The detail page has four sections:

| Section            | Purpose                                                                                                                                                             |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Business terms** | Find the concepts belonging to the glossary. Search names or definitions, filter by publication status or owner, sort alphabetically and open a term's detail page. |
| **Relationships**  | Review and, when authorised, manage the relationship types available within this glossary. A type defines the wording and rules for a connection.                   |
| **Graph**          | Explore the published terms and their actual recorded connections as a business concept model.                                                                      |
| **About**          | Read the glossary's description.                                                                                                                                    |

A relationship type and a relationship are different records. Defining the type “is a kind of” does not create statements between any terms. Those statements must be added to the relevant terms and published.

The catalogue section's **Add / import** menu groups single-item creation, AI-assisted bulk creation and import/export options, separately from the hero's **Actions** menu. In a Business layer Collection, **Add an object or attribute** creates a single item; **Add objects & attributes (AI)** opens bulk creation.

When a Collection or Glossary has no items, its catalogue content shows a shared
guided empty state: contextual introductory copy, the same permission-aware
**Add / import** menu, four numbered interactive tiles and a text-only
**Need more guidance?** bar. The bar directs readers to select the tiles above
for more information about the different aspects of building a Collection or
Glossary; it has no button or separate guide. Each tile opens an accessible
in-app dialog without leaving the current page.
In an empty Collection, select **Add business objects** or **Add business
attributes** to open a contextual explanation with examples. Both dialogs show
how Customer has Customer Address, an Object with its own Attributes. These
tiles provide guidance, not creation forms; use **Add / import** to create items.
Close with **Got it**, the close button, Escape or the backdrop to return to the
same tile without leaving the Collection.

In an empty Glossary, select **Add business terms** to open its own educational
dialog. It explains shared business meaning and lightweight context, not logical
or physical modelling. The illustrative **Active Customer** definition,
examples, related terms and usage contexts are read-only; its chips do not
navigate. A **Focus on business meaning** callout reinforces avoiding technical
or system-specific details. Only **Got it** appears in the footer, and the
information banner has no **Open guide** action. Close with that button, the
close icon, Escape or the backdrop to restore focus to the first tile. Use the
existing **Add / import** menu for actual Term creation or import.

The second Glossary tile, **Write clear definitions**, opens a separate
educational dialog about business language, concise meaning, scope and useful
context. Its illustrative **Customer** examples contrast a technical definition
with business-oriented wording; neither is saved or presented as an approved
enterprise definition. The text-only **Tip** banner suggests checking what a
concept is, what it includes and, where relevant, what it excludes. Only
**Got it** appears in the footer. The close icon, Escape and backdrop also close
the dialog and return focus to the second tile. This guidance does not edit,
validate, score or publish definitions.

The third tile, **Link with relationships**, opens the same educational dialog
in empty Collections and Glossaries. It explains the four starter relationship
types, their technical keys and inverses, and shows directional examples.
Choose the most specific type that correctly expresses the business connection.
This guidance does not create types or relationships or change existing rules.
The fourth tile, **Keep it consistent**, opens one shared educational dialog in
empty Collections and Glossaries. It explains clear naming, definitions, checking
existing concepts and reusing or referencing one authoritative concept rather
than creating independent duplicates. Its information banner is text-only; the
footer contains only **Got it**. Close with that button, the close icon, Escape or
the backdrop to restore focus to the tile. Existing creation and import
workflows remain separate and unchanged.

The guidance's starter labels, descriptions and inverses are generated from
the server's authoritative starter definitions, not from a copy maintained in
the dialog. After those definitions change, run
`cd client && npm run generate:relationship-guidance`; verify alignment with
`npm run generate:relationship-guidance -- --check` from `client/`.
Generation uses the existing server uv environment. No manager-only API call is
needed when a reader opens the dialog.
Loading, failed reads and searches or filters with no matches retain their
separate states. Populated catalogues, heroes, metadata, tabs and filters are
unchanged.

### Import a Collection as virtual references

On a Business layer Collection, signed-in members can choose **Actions → Import as
virtual references**. The existing virtual-reference dialog lists destinations
the member can manage. Select one and choose **Import**.

The import includes every readable, current, non-archived Business Object and
Business Attribute in the source Collection, including drafts, regardless of the
displayed page or filters. Business Terms are not included. References in the
source resolve directly to their authoritative originals; their local definitions
are not copied. Existing destination concepts and local definitions are preserved.
The source and fully adopted destinations are hidden from the selector.

All new references are saved atomically: a failed import leaves no partial set.
Definitions and governance remain authoritative; hierarchies, relationships,
properties and Logical Model mappings are not copied. The confirmation reports
new and skipped references and links to the destination Collection.

## Relationships between glossaries

Relationships keep their source and target terms in their own glossaries. Same-glossary relationships remain available regardless of the cross-glossary settings.

Glossary administrators can manage two independent settings:

- **Allow incoming relationships from other glossaries** makes readable, non-archived Business Terms in this glossary eligible as external targets.
- **Allow outgoing relationships to other glossaries** lets Business Terms in this glossary create external relationships, but only to glossaries that accept incoming relationships.

A cross-glossary relationship can be created only when the source glossary permits outgoing relationships and the target glossary permits incoming relationships. For example, `Application uses Customer` requires the Applications glossary to allow outgoing relationships and the Customer glossary to allow incoming relationships. Enabling only one side is not sufficient.

Relationship glossary and Business Term searches apply this rule on the server and return only glossaries and terms the current user may read. When adding a relationship, the source glossary is included in the target search automatically. Authors can add multiple eligible external glossaries to that search scope; each must accept incoming relationships while the source allows outgoing relationships. Removing an external glossary removes its terms from subsequent searches, and the source glossary cannot be removed.

The relationship-target glossary search is paginated, excludes the source and already-selected glossaries, and counts available, non-archived Business Terms; both draft and published terms are included when the user may read the glossary. The Business Term search accepts repeated `target_glossary_id` query parameters, for example `?source_term_id=123&target_glossary_id=4&target_glossary_id=7&q=customer`. The source glossary remains in the effective search scope even when it is not explicitly listed. Search results are paginated across the combined glossary scope and include each term's `glossary_id`; no per-glossary result counts are returned.

Search results only help authors find candidates. The server revalidates the actual source and target glossaries when a relationship is saved, so a changed setting or manually altered request cannot bypass cross-glossary eligibility.

Turning off either setting prevents new external relationships and changing a draft relationship to a different external target. Existing draft and published relationships are not deleted or hidden; users continue to see the saved relationship in context.

The **Relationship overview** link on the Business Terms section opens a table of recorded assertions. Its filters include Subject, Predicate, Target, Direction and Lifecycle state. Use it to review individual statements and their states; use Graph to understand the published concept model visually.

## Read a Business Term in context

Select a term to read its definition, owner, published version, properties and revision history. See [Business Terms](business-terms.md) for creating, reviewing and publishing definitions.

A **Public** glossary and its **Draft** and **Published** terms are discoverable and readable by every signed-in user, including unassigned Guests. A draft is proposed wording, not an agreed definition. The default Business terms table includes both states; a publication-status filter can narrow the results. **Private** is an access restriction: the glossary and every term inside it require the read rights described below.

A term remains in the glossary that owns its identity. Relationships may connect it to terms in other readable glossaries without moving or duplicating it. A term linked to several [Data Products](data-products.md) still has one canonical identity and definition.

## Explore the graph of Business Terms

Open **Graph** on the glossary detail page. The **Glossary model** view brings together the glossary's published terms, including terms with no connections, and readable published relationships that touch those terms.

![Live glossary graph showing Business Terms as nodes, labelled directed relationships, graph controls and relationship-type filters.](screenshots/glossary-term-graph.png)

_Screenshot of the published Customer & Party glossary model in the running application, captured at a desktop viewport of 1536 × 1024 in the light theme. The loaded model contains ten terms and nine relationships: eight terms belong to this glossary and two provide external context. No graph records were created for this capture._

Read the graph as a set of business statements:

- **A node is a Business Term.** Its name identifies the concept. Select it to review the definition preview and glossary context, then use **View business term** for the complete record.
- **An arrow is a published assertion.** Read from its source term through the relationship label to its target term: for example, “Customer **is a kind of** Party.”
- **The relationship label explains the meaning.** Two connected terms may have different kinds of association. An arrow alone does not tell you whether one term is a subtype, a component or a related concept.
- **A glossary name supplies context.** An external term can appear because a recorded relationship connects it to a term in the selected glossary. This does not mean the external term belongs to this glossary.
- **An isolated node is still a term.** It has no displayed published connection in this model; it has not been excluded merely because it is unconnected.

The glossary model has no starting term and no hop-depth limit around a chosen root. It includes the selected glossary's eligible terms and their incident published relationships, including external endpoints. It does not continue expanding through every concept in an external glossary. Disconnected groups can appear together because they belong to the same glossary.

### Use the graph controls

| Control                      | How it helps                                                                                                                                                             |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Find a term in the graph** | Find and highlight matching loaded term names. This does not create a relationship or search every glossary.                                                             |
| **Relationship types**       | Show or hide types to focus on a particular business question, such as specialisation or composition.                                                                    |
| **Glossaries**               | Show or hide connected glossaries in both graph and list views. In a term graph, options come only from direct incoming or outgoing relationships, not unrelated glossaries or indirect neighbors. The starting term stays visible. |
| **Direction**                | Offers Incoming and outgoing, Outgoing only and Incoming only. These are especially useful in a term-centred exploration, where direction has a starting-term reference. |
| **Fit graph to view**        | Bring the loaded graph into the available canvas.                                                                                                                        |
| **Zoom in / Zoom out**       | Inspect a dense area or regain the wider view.                                                                                                                           |
| **Show as list**             | Review the same graph content in an alternative structured presentation. **Show as graph** returns to the canvas.                                                        |
| **Reset filters**            | Restore the default graph filters and clear the term search.                                                                                                             |

The view reports how many terms and relationships have been received and when loading is complete. The application retrieves paginated graph data; an incomplete page is not presented as a complete glossary model. If loading fails, use **Retry** before treating the visible graph as complete.

Term backgrounds and borders use glossary-specific colors, with matching swatches beside the glossary filters. The starting term retains its highlighted appearance. Select a term or use the list view to read its glossary name; color is not the only way to identify its context. Glossary choices remain available when unchecked, and **Reset filters** restores them.

Only readable, published, non-archived terms and published assertions appear. A working draft, retired assertion or archived term is omitted, and the graph does not traverse through it. Empty graph content therefore does not establish that no draft proposals exist.

## Understand relationship types

A relationship expresses a directed statement with three parts: **source term → relationship type → target term**. The type belongs to the source term's glossary, and the target can belong to another readable glossary.

The optional starter vocabulary provides these types:

| Type                                 | How to read it                         | Business interpretation                                                                                                    |
| ------------------------------------ | -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| **is a kind of** (`is_a`)            | Specific concept → broader concept.    | A subtype or specialisation. “Customer is a kind of Party” places the more specific concept first.                         |
| **is part of** (`part_of`)           | Component → whole.                     | Composition, rather than a subtype. A part is not necessarily a kind of the thing it belongs to.                           |
| **is derived from** (`derived_from`) | Derived concept → originating concept. | The concept is based on or originates from the target. This is a business-term assertion, not technical data-flow lineage. |
| **is related to** (`related_to`)     | Source concept → associated concept.   | A general association whose precise business context should be understood from the definitions.                            |

An inverse label gives a readable wording for the opposite perspective, such as “has subtype.” It does not store a second reverse assertion. Even a type labelled “is related to” does not automatically create a reciprocal relationship.

Hierarchical types must not form cycles. A sequence that eventually makes a concept its own ancestor is invalid. Relationship-type settings also specify whether self-links are permitted and whether non-hierarchical cycles are allowed. These rules prevent some inconsistent structures; they do not replace a business review of the statement's meaning.

The glossary's **Relationships** section lets authorised editors create types, inspect their labels and rules, and retire or reactivate them. Types use a stable key within the glossary. Existing constraints cannot simply be changed once assertions use them, because that could invalidate recorded statements.

**Add starter relationships** adds missing starter type definitions. It preserves existing definitions and does not generate term-to-term connections. Retiring a type prevents new assertions of that type; it is separate from withdrawing a particular published statement.

## Create and review term relationships

1. Open the source Business Term and its **Relationships** section, or the relationship area in its editor.
2. Select **Add relationship**.
3. Choose a type available in the source term's glossary and select the target term.
4. Review the complete statement, including its direction and the target's definition.
5. Save the proposal as a draft.
6. Arrange publication of the source term's working revision by an authorised publisher.

Publication applies the term's pending reviewed content, including definition, property, relationship and Data Product-link proposals in that revision. Saving a draft does not make the assertion appear in the published graph.

To withdraw a published assertion, request **Retire**, then publish the source term's working revision. The relationship remains published until that publication. **Cancel retirement** withdraws the proposal; discarding the whole working draft also discards its unpublished changes. See [term revision guidance](business-terms.md#revise-and-publish-a-definition) before discarding or publishing.

### Explore from one term

A term's own **Relationships** page offers a neighbourhood view, initially exploring three relationship hops around that term. Unlike the glossary model, this graph has a starting term. Incoming assertions point to it; outgoing assertions start from it.

Selecting another term can offer **Expand relationships**, **Load more** or **Collapse**, depending on the loaded state. These controls explore recorded content; they do not create associations. The term-centred view is useful for a focused question, while the glossary model helps you understand the vocabulary as a whole.

## Import an existing vocabulary

Use **Import taxonomy** to validate and preview an uploaded Turtle vocabulary, resolve external references and import eligible content as drafts. Review and publication remain separate steps. Follow [Importing Taxonomies](taxonomy-import.md) for file limits, mappings, diagnostics and repeat-import behaviour.

## Ownership, visibility and maintenance

On Collection and Glossary detail pages, Ownership and Tags sit directly below the catalogue content, independently of the filter sidebar's height. They appear side by side on wider screens and stack below the results on mobile.

Administrators and people with an active Data Steward, Lead Data Steward or Data Domain Owner responsibility in the glossary's exact domain can maintain its catalogue content and relationship types, subject to read access. The named Glossary Owner is responsible for the collection, but owner assignment alone does not grant governance editing rights.

Lead Data Stewards and Data Domain Owners in the applicable domain, and administrators, can publish Business Term revisions. Responsibility in a parent domain does not automatically grant these rights in child domains.

Private glossaries and all their Business Terms are visible only to the Glossary Owner, administrators, or users assigned Steward, Lead Data Steward or Data Domain Owner in the glossary's exact domain. Responsibility in another or parent domain and Business Term ownership alone grant no private-glossary read access. Unauthorised readers receive `404` for direct glossary and term reads. Lists, search, ownership previews and counts, breadcrumbs and published relationship graphs omit private content; graphs never traverse through hidden terms. Private terms are excluded from the shared semantic index and from the context of related products and Use Cases. Public draft terms remain available through keyword search and glossary browsing. Independent agent credentials retain their explicitly configured scope and tool grants.

To create a glossary, use **Create new glossary** from the listing. Provide a name, description, domain, owner, visibility and an optional parent glossary. A parent organises collections; it does not move their terms into one combined glossary. The parent must be an existing permitted glossary, and the hierarchy cannot refer back to itself.

Non-administrators create glossaries with themselves as owner; only administrators can transfer ownership. Moving a glossary requires management authority in both its current and destination domains. The current form's **Edit** action maintains the saved descriptive information and relationships between glossaries.

Deleting a glossary is blocked while it contains terms, relationship types or child glossaries. Removing a glossary is therefore different from archiving a term or retiring an assertion. Resolve the dependent content through its appropriate governance workflow.

## Connect shared language to data use

Business relationships explain meaning. [Technical Lineage](technical-lineage.md) instead records data flowing between tables or columns; its arrows follow upstream source → downstream target. Do not read a Business Term's “is derived from” statement as proof of an implemented transformation.

Link terms to [Data Products](data-products.md#maintain-business-context) to make products easier to interpret, and to [Use Cases](use-cases.md#business-meaning-and-supporting-products) to clarify the business scenario. [Ask the Agent](agentic-chat.md) can help discover and explain terms, while [semantic indexing](semantic-indexing.md#what-is-indexed) uses eligible published terms and their curated context. Similarity-based discovery does not create glossary assertions.

A definition, relationship or graph does not approve the use of data. Follow the relevant [Data Use Contract](data-use-contracts.md) process for a specific intended use.

Return to the [Marketplace guide](README.md), or continue to the [Business Terms guide](business-terms.md).
