# Business Terms — Design, publication and relationship principles

This file defines the required behavior of Business Terms, Business Objects, and Business Attributes.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

Marketplace records shared business meaning and shows how that meaning connects to data. A Business Term defines vocabulary and can link directly to the physical Data Assets that implement it. Business Objects and Business Attributes form the conceptual Business layer. They describe what the business recognizes and how it describes it, and reach physical Data Assets through a Logical Data Model.

All three kinds support governed publication, stable identities, and revision history. Marketplace also supports reuse across Collections, directed relationships, and criticality in a defined business context.

## 1. Give each kind a distinct role

| Kind | Responsibility | Path to physical data |
| --- | --- | --- |
| Business Term | Defines a piece of shared vocabulary in a Glossary. | Explicit Business Term–Asset mappings to eligible Data Assets. |
| Business Object | Describes a business concept such as Customer or Sales Order. Its definition can describe characteristics, relationships, and business rules. | A published Logical Entity represents the Object. An explicit physical mapping identifies the implementing Asset. |
| Business Attribute | Describes a characteristic of a Business Object, such as Order Date. It should normally express a single business value. | A published Logical Attribute represents the Attribute. An explicit physical mapping identifies the implementing Column Asset. |

A Collection is the Business layer name for the shared Glossary container. Creating a Collection or adding or drafting a Business Object or Attribute records Collection intent, which persists even if its contents later change. All three kinds use the same underlying Business Term identity and publication model. A kind change follows the reviewed publication workflow and preserves identity and history. An authoritative concept with virtual references must preserve the kind those references depend on.

## 2. Govern every link to physical data

A direct Business Term–Asset mapping is an explicit assertion that a Data Asset implements a Business Term. The Glossary and the Asset's Source System must belong to the same Data Domain. An Asset with a missing or unassigned Source System is ineligible, including for administrators. Manual and AI-assisted mapping must respect the same boundary. A suggestion becomes a mapping only through authorized acceptance.

Business layer linkage preserves the level of each concept. Business Objects map to Logical Entities and Business Attributes map to Logical Attributes. New physical mappings link Entities to Tables and Attributes to Columns. The Business and Logical editors maintain the same association, and each Business concept selects at most one active logical representation through its editor. Replacing a selection retains retired mapping history and preserves the physical mapping. Logical models and concepts must be published to serve as current representations.

Every step in the path requires an explicit mapping. A displayed parent Entity, Table, namespace, or Source System provides context. Product membership, physical containment, and a conceptual relationship do not imply another mapping or establish data-movement lineage.

## 3. Publish reviewed meaning under a stable identity

Native Business Terms, Objects, and Attributes each have a stable identity and use the same numbered revision workflow. A working revision holds proposed meaning while the current published revision remains visible to authorized readers. Publishing requires authority for the action and current contribution policy. The operation targets the exact working revision and checks concurrency before replacing the current publication.

Successful publication preserves the previous revision as history and applies staged outgoing relationship and Data Product link changes in the same transaction. Discarding the working revision discards those staged changes and leaves the published state in place. Direct Asset mappings and Logical Model mappings have their own management rules.

## 4. Reuse an authoritative concept through a virtual reference

A Collection can import a readable, active Business Object or Business Attribute from another Collection as a virtual reference. The reference has its own stable identity in the destination and points directly to the authoritative concept, even when the import starts from an existing reference. Each destination can hold one reference to the same authoritative concept. Import requires authority in the destination and preserves the source's read restrictions.

Shared meaning, ownership, archive state, and semantic publication come from the authoritative concept. The destination can add a local definition alongside the authoritative definition. The local definition has no separate semantic version and changes only that reference. Import copies no hierarchy, relationships, Logical Model mappings, or semantic history.

A virtual reference can have its own relationships and Logical Model mapping. Local relationship and Data Product link changes can have a context-only review revision. Its numbering tracks local review history. The authoritative concept remains the source of semantic versions. The **Used in** view lists readable Collections containing effective references to the authoritative concept.

## 5. Treat incoming and outgoing connections as views of one assertion

A relationship states that a source concept relates to a target concept through a Glossary-owned relationship type. The source sees it as outgoing. The target sees it as incoming and can display an inverse label when the type supplies one. A reverse assertion requires a separate relationship.

The source concept's Glossary owns the assertion and supplies the relationship type. Authorized source-side contributors manage it. New assertions use active types and must satisfy the type's rules for self-links and cycles. Hierarchical types are acyclic.

| Connection | Required policy |
| --- | --- |
| Within one Glossary or Collection | Ordinary relationship authority and type constraints apply. |
| Across Glossaries or Collections | The source must allow outgoing cross-Glossary relationships, and the target must allow incoming cross-Glossary relationships. The target must be readable and active. Both settings default to off. |

Changing either cross-Glossary setting governs new external links and target changes. Existing assertions remain subject to ordinary visibility and publication rules. A new relationship starts as a draft in the source concept's working revision. Withdrawing a published relationship stages its retirement. The current assertion remains visible until publication applies the change, and retired assertions remain in history.

## 6. Record criticality where its business context is known

Formal concept criticality belongs on a Critical Data Element designation for a stable Business Term, Business Object, or Business Attribute. A designation has an explicit Data Domain or enterprise scope, justification, and its own approval and retirement lifecycle. Its criticality stays at the business level and does not propagate through Logical Model mappings to physical Data Assets.

A relationship can independently designate its target as critical **in the context of its source**. For example, Order Date can be critical to Sales Order through one relationship, while another source's relationship to Order Date carries its own designation. An incoming view preserves the original source context. An unset critical flag means the target has no critical designation on that assertion. Relationship criticality does not create a Critical Data Element designation or change another relationship.

Changing criticality on a published relationship stages a replacement in the source's working revision. Until publication succeeds, readers see the original assertion. Publication activates the replacement and preserves the original in history.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Concept kinds and mappings | Regular Business Terms can map directly within their Data Domain. Objects and Attributes reach physical Assets through explicit, level-preserving published logical representations. |
| Publication and history | Publishing an exact working revision preserves stable identity and prior revisions. Failed or stale submissions leave the previous published state intact. |
| Virtual references | The destination can add local context and links. Shared meaning follows the authoritative concept, and importing preserves source visibility. |
| Relationships | Incoming and outgoing views retain one direction and source ownership. New cross-Glossary links require permission on both sides, and staged changes become effective through source publication. |
| Criticality | Concept designations retain their governance scope. Relationship criticality applies only to the target in that assertion's source context. Neither propagates to physical Data Assets. |
