# Classifications — Design, assignment and inheritance principles

This file defines the required behavior of confidentiality classifications.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A confidentiality classification records the confidentiality level that applies to a governed catalogue record. Marketplace shows the effective level and the applicable reasons for it. A Tag can contribute a classification when an administrator explicitly assigns a level to that Tag and the Tag is applied to an eligible record. Source access and catalogue visibility follow their own policies.

## 1. Use one fixed confidentiality scale

| Level | Rank | Intended handling |
| --- | --- | --- |
| Public | 1 | Suitable for public disclosure. |
| Internal | 2 | Intended for internal use. |
| Confidential | 3 | Restricted to authorized recipients. |
| Highly Confidential | 4 | Requires the most restrictive confidentiality handling. |

These are fixed application reference values. **Unclassified** means there is no applicable direct or inherited assignment. Public requires an applicable Public assignment.

Administrators can assign one direct level per Data Asset, Critical Data Element (CDE), Data Product, or Tag. Changes validate the target and use the assignment's row version to guard against stale updates and removals. A direct assignment on a governed entity also requires the applicable domain contribution policy. Global Tag classification is platform configuration. Business Terms, Glossaries, and Use Cases can carry Tags, while direct confidentiality assignments are limited to the four supported target kinds.

## 2. Calculate the effective level from all applicable sources

The effective classification is the highest-ranked direct or inherited assignment. A direct Internal assignment leaves an applicable inherited Confidential level in force. If that inheritance path is removed, Marketplace recalculates the result and shows the highest remaining level.

When several origins contribute the highest level, each contributes independently. Several paths from the same origin count as one source. Marketplace calculates the effective level from current assignments and relationships. A committed change takes effect on the next read without copying labels onto receiving records.

## 3. Propagate confidentiality only through supported relationships

| Origin | Receivers and conditions |
| --- | --- |
| Database Asset | Descendant Tables and Columns through valid downward physical containment. |
| Table Asset | Contained Columns through valid downward physical containment. |
| Critical Data Element | Assets found through its Business Term's published Product associations, then through published Products' memberships to non-archived Assets. |
| Data Product | Its explicitly linked Assets. This path applies regardless of Product publication status. |
| Tag | Data Assets, Critical Data Elements, and Data Products directly assigned the Tag. The receiving record can pass on the level through its own supported paths. |

Database inheritance can pass through intermediate Catalogs, Schemas, and Views to eligible Tables and Columns. Those intermediate Assets can have their own direct or Tag-derived level, but their own level does not pass to descendants through containment. A Database or Table can convey an inherited level through its eligible containment path.

The CDE path uses its Business Term and published Data Products to identify receiving Assets. The Term and those Products receive no classification through that lookup. A direct Business Term–Asset mapping or a Logical Data Model mapping does not carry confidentiality. Inheritance is one-way. Lineage, shared ownership, and shared Data Domains do not create additional paths.

## 4. Give Tags an explicit classification when they should contribute one

Tags are reusable metadata labels. A Tag's name has no built-in confidentiality rank. The administrator's direct classification assignment to the Tag and the governed assignment of that Tag to a record are separate actions.

For example, an administrator can give a Tag named **GDPR** a direct **Confidential** assignment. If an authorized contributor applies that Tag to a Data Product, it contributes Confidential to the Product, its linked Assets, and eligible contained Tables or Columns. Any applicable Highly Confidential assignment still wins. Applying the same Tag to a Business Term, Glossary, or Use Case adds the metadata label without creating a confidentiality path.

Making a Tag inactive prevents new assignments and preserves existing links and their classification effect. Removing the Tag from a record removes that path. Removing the classification from the Tag removes its contribution wherever the Tag is used while preserving the Tag links. Retiring a CDE likewise preserves existing classification assignments and their applicable paths.

## 5. Show the effective level, its sources, and the impact of a change

Catalogue detail shows the effective level and available sources under the reader's existing visibility rules. An unreadable source can still contribute its classification while its identity is withheld. Effective discovery groups an entity by its highest level. Direct-assignment discovery can show a different level because it reports the entity's own assignment.

Administrators can preview assigning, replacing, or removing a direct level. The preview reports the records whose effective classification would change after considering all other applicable sources. The current propagation view reports the downstream records reachable through supported paths, including records that already have a higher effective level.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Direct assignment | Only fixed levels and supported target kinds are accepted. Concurrent edits preserve a single authoritative assignment. |
| Precedence | The highest applicable level wins. Removing a source reveals the next applicable level or Unclassified. Tied origins are preserved and duplicate paths are deduplicated. |
| Tag contribution | A configured GDPR Tag contributes on Assets, CDEs, or Products where it is directly applied. Its name alone contributes no level. Inactivation preserves existing paths. |
| Inheritance boundaries | Only supported paths propagate. CDE lookup requires published links and Products, and containment never propagates upward. |
| Visibility and impact | An unreadable source retains its effect while its identity stays private. Impact preview counts effective changes separately from the downstream footprint. |
