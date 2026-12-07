# Logical Data Models — Design, publication and mapping principles

This file defines the required behavior of Logical Data Models.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Logical Data Model connects the conceptual Business layer to physical Data Assets. It describes the structure of the data through Logical Entities, Logical Attributes, Data Types, and Relationships. Explicit mappings show which logical concept represents a Business Object or Business Attribute and which physical Asset implements it.

The two mappings answer different questions. A Business Object such as Customer can be represented by a Logical Entity. A physical customer table can implement that Entity. A Business Attribute such as Customer Birth Date can be represented by a Logical Attribute, which has its own mapping to a physical column. Either mapping can exist while the other is still missing.

## 1. Preserve the level of each concept

| Business concept | Logical representation | Physical implementation |
| --- | --- | --- |
| Business Object | Logical Entity | Table Asset |
| Business Attribute | Logical Attribute | Column Asset |

Business Terms of kind Business Term have their own direct Asset mapping rules. Business Objects and Attributes reach physical Assets through their logical representations.

Each mapping is an explicit assertion between stable records. Matching names, data types, shared Data Domains, and containment are insufficient evidence of a mapping. A parent Entity or Table can provide context for an Attribute or Column. Mapping an Entity to a Table does not map its Attributes to Columns, and mapping an Attribute to a Column does not map their parents.

Physical subtype eligibility depends on the operation. For example, the logical-side editor also accepts Collection and Field Assets at the corresponding levels, and previously recorded View mappings can be represented in Business layer linkage. Each read or write applies its supported subtype rules.

## 2. Keep logical structure and mapping evidence distinct

A Logical Data Model contains Logical Entities and their Attributes, model-scoped Logical Data Types, and directed Logical Relationships. An Entity describes a logical structure and its Attributes describe the values it carries. A Logical Relationship records its endpoints and multiplicities and can record explicit Attribute pairs, including composite relationships. Entity relationships can cross model boundaries. Links between model containers are managed separately.

A Logical Relationship describes how logical concepts relate. The Business and physical mappings describe representation and implementation. An identifier flag, relationship endpoint, or relationship pair does not establish a physical mapping or a Data Flow edge.

## 3. Govern the model and its links through the responsible teams

A Logical Data Model can have an assigned Data Domain, an Application Domain, or both. Create and update operations require at least one assignment. Data Domain authority follows the exact-domain governance team. Application Domain authority follows the responsible owner or assigned Data Custodians of the exact Application Domain. Administrators may manage both assignments. Either responsible team can maintain the model while preserving assignments outside its authority. Changing or removing an assignment requires authority over the affected current and replacement domains. Existing unassigned models remain readable under the published catalogue rules.

The model's Application Domain is an explicit assignment. A physical implementation has its own Application Domain context through its Source System. Creating a mapping does not transfer either assignment.

## 4. Maintain one canonical mapping from either side

The Logical Entity or Attribute editor selects at most one active Business concept and one active physical implementation for that logical concept. The Business Object or Attribute editor and the Table or Column editor maintain the same canonical associations from their respective sides. Reverse edits check Business governance or Asset custody as applicable and cannot take over a logical concept already linked to a different record on that side.

Mapping saves revalidate the selected records and relevant authority. Replacing a selection retains mapping history and leaves the other side's mapping in place when editing from the Business or Asset side. Imported logical properties and metadata on linked records are maintained through their own workflows. Collection, Logical Data Model, Database, and Schema picker scopes help find eligible records. Only a saved selection establishes a mapping.

AI-assisted analysis proposes links for review. Approval rechecks the proposal against current scope, eligibility, and authority before creating the canonical association.

## 5. Publish reviewed structure and protect mapped identities

DBML import previews the changes before publication. Confirmation checks the signed review against the file, options, actor, and current model state. A successful confirmation publishes the model and imported contents atomically.

| Import mode | Effect |
| --- | --- |
| Create | Publishes a new Logical Data Model. |
| Merge | Updates matching Entity and Attribute codes and named Relationships. Keeps existing contents omitted from the file. |
| Synchronize | Updates matching contents and removes eligible contents omitted from the file. |
| Replace | Keeps the model container and resets the identities of its contents. |

Mappings and retained references can block removals. Permanent model deletion requires authority over all assigned domains, or administrator authority for an unassigned model. It must preserve linked Business concepts, physical Assets, and audit history. The model's source version is separate from row versions used to guard concurrent edits.

## 6. Show what is linked and where evidence ends

Catalogue browsing and linkage use published models and concepts. Business layer linkage follows active, explicit mappings and can show an unmapped Business concept or a published logical representation with no physical implementation. A missing implementation remains visible as a gap. Read projections respect the visibility of their endpoints.

Logical diagrams show published structure and declared relationships. Business layer linkage shows representation and implementation. Data Explorer can continue through explicit Data Product memberships and registered Use Case consumption. These views do not grant access to data in the external platform.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Representation and implementation | Object–Entity and Attribute–Attribute paths preserve their levels, show missing mappings, and derive no extra links from names or containment. |
| Mapping lifecycle | Editing from either side uses the canonical association, rejects ineligible selections, and retains replaced mapping history. |
| Domain governance | Changes check the relevant model, Business, and Asset authority while preserving independent domain assignments. |
| Reviewed publication | Imports apply the reviewed mode atomically, reject stale reviews, and protect mapped or referenced records from removal. |
| Read projections | Linkage follows active assertions through published concepts. Diagrams preserve explicit logical relationships and distinguish cross-model context. |
