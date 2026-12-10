# Tags — Design, assignment and discovery principles

This file defines the required behavior of Tags.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Tag is a reusable Marketplace label that helps people find related catalogue records across Data Domains. For example, **Regulatory Reporting** can connect the Glossary that defines the vocabulary, the Use Case that explains the business need, and the Data Product that supplies the data. A Tag assignment records a direct link between the shared label and one catalogue record.

Tags can also contribute to confidentiality when an administrator gives the Tag a classification and it is applied to an eligible record. The Tag's name and color serve discovery and display. Ownership, publication, and data access continue to follow the policies of the tagged record.

## 1. Maintain one shared Tag catalogue

A Tag has a stable identity, a unique name, a unique normalized slug, and an active status. A description can explain when to use it, and an optional color helps readers recognize it. Tags form a flat vocabulary shared across Marketplace.

Only administrators can create, edit, deactivate, reactivate, or delete global Tag definitions. An edit changes the shared definition wherever it is used. Contributors with assignment authority select from the existing vocabulary and manage the links on the records they govern.

## 2. Govern assignment through the target record

| Target | Who can assign or remove Tags |
| --- | --- |
| Business Term, Business Object, or Business Attribute | Administrators and authorized governance users in the containing Glossary or Collection's exact Data Domain. Archived concepts retain read-only assignments until restored. |
| Glossary or Collection | Administrators and users with the applicable exact-domain Glossary management authority. |
| Data Product | Administrators and authorized governance users in the Product's exact Data Domain. |
| Use Case | Administrators, the domain's functional owner, and authorized members of its exact-domain governance team. |
| Data Asset | Administrators, authorized governance users in the Asset's effective Data Domain, or users with applicable Asset management authority through the Application Domain hierarchy. |
| Critical Data Element | Users with edit authority on the designation. Enterprise designations are administrator-managed, and domain designations use exact-domain governance. Retired designations retain read-only assignments. |

The server checks that the target exists and is readable, then checks current assignment authority and applicable contribution policy. Asset tagging authority is limited to Tag assignments. Tags on a Business Term and on its Critical Data Element designations are maintained independently.

## 3. Preserve assignment identity and lifecycle

A Tag can be assigned only once to the same record. A new assignment requires an active Tag and records the assigning user. A reviewed selection is saved atomically. If the saved selection changed after the editor loaded, the stale save is rejected so the user can review the current links.

| Operation | Effect |
| --- | --- |
| Remove a Tag from one record | Removes that assignment and leaves the shared definition and other assignments available. |
| Deactivate a Tag | Prevents new assignments. Existing assignments remain readable and can be retained or removed under the target's policy. |
| Delete a Tag | Removes the shared definition, its assignments, and its direct confidentiality assignment in the same transaction. |

Deleting a tagged record removes its assignments through the record's cleanup workflow. Removing the assigning user clears attribution while preserving the link.

## 4. Keep discovery within ordinary catalogue visibility

Browsing through a Tag returns directly tagged records that the caller can discover. Reverse lookup checks target visibility before counting and paging, so a shared Tag cannot expose a private Glossary, Business Term, or Critical Data Element. Historical detail and ordinary discovery can apply different lifecycle rules.

Where a catalogue supports filtering by several Tags, **All** requires every selected Tag and **Any** requires at least one. Filters match direct assignments. A record can inherit a confidentiality level from a Tag elsewhere in the graph while having no direct assignment to that Tag.

## 5. Contribute confidentiality through an explicit classification

An administrator can assign one of the fixed confidentiality levels directly to a Tag. For example, if the administrator assigns **Confidential** to a Tag named **GDPR**, that Tag contributes Confidential to each Data Asset, Critical Data Element, or Data Product that has a manually managed link to that Tag. Those receivers can pass the classification through the supported confidentiality paths. The most restrictive applicable level wins, including any higher level from another Tag or a direct assignment.

A Tag name alone contributes no confidentiality level. Applying a classified Tag to a Business Term, Business Object, Business Attribute, Glossary, Collection, or Use Case adds the discovery label without creating a confidentiality path. Removing a qualifying Tag assignment removes that path. Removing the classification from the Tag removes its contribution everywhere while preserving its assignments. Deactivation preserves the classification effect of existing links. See the [Classifications rulebook](../classifications/README.md) for the supported propagation paths and impact preview.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Shared definitions | Administrators manage the global vocabulary. Source scans register names they encounter. Names and normalized slugs remain unique, and edits appear wherever the Tag is assigned. |
| Assignment authority | Each supported target enforces its current visibility, governance, lifecycle, and contribution rules. Stale selections leave the saved links intact. |
| Lifecycle | Manual assignment requires an active Tag. Existing links remain readable, and deletion removes links and the Tag's direct classification together. |
| Discovery | Results and counts follow target visibility. Tag filters use direct assignments and respect All and Any matching. |
| Confidentiality | A configured level contributes only through eligible direct receivers and supported downstream paths. Removing the final qualifying path recalculates the effective level from the remaining sources. |

## Tags discovered from Unity Catalog

Tag names share one case-insensitive registry. Manual and discovered names are
trimmed and stored in lowercase, with a unique database constraint on the
canonical name. Names may contain up to 256 characters.
The registry slug remains a separate case-insensitive identifier. The scanner
generates a deterministic slug for unfamiliar keys and retains the description,
color, active status, slug and ID of existing definitions.

Each assignment is uniquely identified by tag ID, target type, target ID and
source system. A null source represents a manual link, including links
whose original author no longer exists. A manual link and a discovered link
for the same key can coexist. Each is shown separately on asset details and
manual editing only affects the manual link. SQL null represents an omitted
value, and an empty string represents a supplied empty value. Search and
filtering continue to use tag IDs and return a matching asset once regardless
of how many origins assigned the tag. Asset detail shows inherited source tags
separately. A direct source value overrides a schema value, and a schema value
overrides a catalog value. Columns and storage files do not inherit source
tags. Derived tags do not create assignment rows. Discovered links do not
participate in confidentiality classification propagation.

The scan resolves distinct names once per bounded persistence batch. PostgreSQL
handles concurrent registrations atomically. Link reconciliation updates only
changed values, removes missing links only after an authoritative read for that
asset, and preserves the tag definition. Missing assets retain their historical
assignments until the existing source purge removes their links.
