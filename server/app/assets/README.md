# Data Assets — Design, ownership and lifecycle principles

This file defines the required behavior of Data Assets.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Data Asset is a Marketplace record of a physical data object, such as a Catalog, Schema, Table, View, or Column. Assets can be discovered by scanning a Source System or maintained manually. Marketplace uses the Asset's identity to connect technical metadata, business meaning, ownership, and Data Quality evidence. The external platform governs access to the underlying data.

## 1. Keep the Definition and its provenance

An Asset can have a **Definition** that explains what it represents. A source scan can supply the initial Definition. For example, the Unity Catalog connector imports a reported object comment as the Asset's description.

Connectors that track field ownership may refresh a source-managed Definition. Omission means the source did not supply a description in that observation and preserves the existing text. An explicitly reported null or empty comment is distinct from omission and can clear source-managed text. An authorized Marketplace edit takes precedence over subsequent source observations. Existing text with no established source ownership is preserved. Source synchronization also preserves curated Data Owner assignments.

## 2. Inherit the named Data Owner through containment

An Asset can have an explicit Data Owner and a date from which that person is accountable. An explicit assignment takes precedence. Otherwise, Marketplace follows incoming `contains` connections and uses the nearest assigned ancestor. A Schema's Data Owner therefore applies to its contained Tables and Columns unless an Asset itself or a closer container has an assignment.

Marketplace resolves inheritance on read and shows the original assignment date and the Asset that supplies it. Assignments are not copied to descendants. Clearing an explicit owner restores inheritance or leaves the Asset unowned if no containing ancestor has an owner. Conflicting owners at the same nearest depth are shown as a conflict. An explicit assignment or correction to the containing Assets can resolve it. Lineage connections do not convey ownership.

## 3. Resolve the optional Data Domain separately

The effective Data Domain identifies the Asset's business governance scope. An explicit Asset assignment takes precedence. Otherwise, Marketplace evaluates the applicable published container mapping and policy defaults, including the Source System's domain where applicable. A mapped container can supply the Data Domain for its descendants. A closer applicable mapping or explicit Asset assignment determines a different outcome where the policy allows it.

Enterprise Shared Capability and Unassigned are distinct outcomes without a specific Data Domain. Marketplace uses the effective domain for applicable catalogue filters, reporting, and governance checks. This resolution is independent of the named Data Owner and the technical custody associated with the Source System's Application Domain.

## 4. Require scan evidence before marking an Asset Missing

A qualifying completed scan can mark a previously discovered Active or Deprecated Asset **Missing** when it no longer reports the object in a scope it fully and reliably enumerated. An excluded, unrequested, inaccessible, or incompletely enumerated scope cannot establish absence. A completed scope can be reconciled even when a sibling scope is incomplete. Failed and cancelled scans do not finalize missing reconciliation.

Marking an Asset Missing preserves its identity, relationships, and evidence. When a later scan observes the same Asset, synchronization can restore its earlier Active or Deprecated state using the recorded lifecycle state. A scan does not reactivate an archived Asset. Product compatibility is assessed against the published release using its own evidence requirements.

## 5. Distinguish archival, permanent removal, and unlinking

| Operation | Effect |
| --- | --- |
| Archive an Asset | Changes the Marketplace lifecycle to Archived and keeps the catalogue record and protected Product memberships. Ordinary Asset archival removes Tag assignments. Canonical Manual Assets follow their own archive and restore workflow, which reserves their names and keeps their links. |
| Delete a Source System and retain its Assets | Keeps Asset identities, metadata, history, lifecycle, mappings, and quality records. Assets become manually maintained, with their current Data Domain context retained and the deleted source registration removed. |
| Delete a Source System and permanently remove its Assets | Removes the Asset records and associated catalogue mappings, technical relationships, and Asset-specific quality evidence under the governed deletion workflow. Removal of an Asset promised by a current published Data Product release records a Broken compatibility finding. |
| Remove an eligible association | Removes or retires the association under its own lifecycle rules. The Asset remains in Marketplace. Published Product memberships are protected from ordinary unlinking. |

These operations change Marketplace records. They do not delete objects or data in the external platform.

## 6. Link business meaning through explicit mappings

A Business Term of kind Business Term can map directly to an eligible Asset. The Term's Glossary must match the Asset's effective Data Domain, and the Asset must have an eligible Source System. A shared name, an inherited domain, or membership in the same Product does not create a mapping.

A physical Table can implement a published Logical Entity, and a physical Column can implement a published Logical Attribute. These are canonical mappings maintained from the Asset or Logical Data Model side under the relevant authority. Business Objects and Business Attributes reach those physical implementations through their logical representations. A Table mapping does not imply matching Column mappings. Containment provides context, and technical lineage records separate Data Flow evidence.

## 7. Tie Data Quality results to the Asset that was checked

A Data Quality Check belongs to one physical Asset. A Data Quality Execution can report on more than one Asset, and each Result is stored against its Check and Execution. Per-Asset assessments summarize applicable evidence while retaining assessment history. Missing, stale, or unevaluated evidence does not count as a pass.

Where Marketplace shows hierarchical Data Quality, it evaluates eligible checks on the selected Asset and its reachable contained descendants. Each Asset and Check contributes once. The summary does not copy results onto parents or change direct Assessment history. A logical mapping or Business Term link does not create a Check or a Result.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Definition | Source comments can populate source-managed Definitions. Omitted comments preserve existing text, and a later scan preserves curated wording. |
| Ownership and domain | Explicit assignments take precedence in their respective rules. Containment inheritance exposes owner provenance and conflicts. Domain resolution preserves the distinction between shared and unassigned Assets. |
| Scan lifecycle | Complete, eligible scope can mark absent Assets Missing. Incomplete scope preserves records and uncertainty. Reappearance restores the recorded lifecycle where applicable. |
| Removal | Archival preserves identity and protected memberships. Source deletion follows the chosen retention outcome and records applicable Product compatibility findings. |
| Business linkage | Direct, logical, and Product associations remain explicit and observe their own eligibility and authorization rules. |
| Quality evidence | Results retain their Check and Execution identity. Hierarchical summaries count eligible descendants once and preserve direct history. |
