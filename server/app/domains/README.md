# Data Domains — Design, ownership and stewardship principles

This file defines the required behavior of Data Domains.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Data Domain defines a functional boundary for business ownership of data. It identifies a business area such as Customer or Finance, explains its scope, and names the people accountable for governing its data and the value it delivers. Marketplace uses that boundary to assign catalogue records, route stewardship work, and decide who can contribute.

A Data Domain can span several Source Systems. A Source System can also contain Assets governed by different Data Domains. Application Domains organize technical responsibilities, including custody of Assets through their Source Systems. Marketplace evaluates business governance and technical custody under their respective policies.

## 1. Give each domain a clear scope and accountable owner

Every Data Domain has a stable identity, a name, a description of its scope, and one functional owner. A domain can stand on its own or belong to one parent. Each subdomain has its own functional owner and governance team. The hierarchy is acyclic and supports at most three levels, including the root.

Administrators can create top-level domains. The immediate parent's Data Domain Owner can create and maintain direct child domain records within the allowed scope. That authority over a child record does not extend to the child's stewardship assignments or governed content. Catalogue actions that require domain responsibility check the exact domain. A view can explicitly include descendants, as the Data Assets tab does, without extending write authority.

## 2. Assign governance responsibilities to people

| Role | Responsibility |
| --- | --- |
| Data Domain Owner | Holds senior accountability for data governance, quality, and value delivery within the domain. The functional owner field is authoritative and stays synchronized with the Data Domain Owner responsibility. |
| Lead Data Steward | Coordinates the domain's stewardship work. An assigned Lead Data Steward can manage its stewardship assignments and has publication authority for workflows such as Business Term and Data Product publication. |
| Data Steward | Carries out day-to-day stewardship and can maintain governed catalogue content where the operation permits. |

Administrators can transfer functional ownership. The change updates the canonical owner and the corresponding responsibility together. Administrators, the domain's functional owner, and its Lead Data Stewards can manage stewardship assignments for that domain.

Each operation checks the authority it requires. A named Data Product Owner or Glossary Owner identifies accountability for that record. Editing, publication, and approval follow the rules for the specific operation.

## 3. Assign catalogue records to their accountable domain

| Catalogue record | Data Domain rule |
| --- | --- |
| Data Product | Every Product entry belongs to one accountable Data Domain and has its own Data Product Owner. Output Assets must meet the Product's exact-domain eligibility rule. |
| Use Case | Every Use Case belongs to one Data Domain and has its own accountable owner. Supporting Products and Business Terms are linked explicitly. Those links do not change the Use Case's domain. |
| Glossary or Collection | Each belongs to one Data Domain. A Collection is the Business layer form of a Glossary. Business Terms, Business Objects, and Business Attributes are governed through their containing Glossary or Collection. |
| Physical Data Asset | A Data Domain assignment is optional. When an Asset has an effective Data Domain, Marketplace uses it for applicable governance decisions, filters, and reporting. |

A shared Data Domain establishes a common governance boundary. Product membership, Use Case support, and semantic mappings each require their own explicit relationships.

## 4. Resolve physical Asset assignments consistently

An explicit Asset Data Domain assignment takes precedence. Otherwise, Marketplace resolves the effective domain using applicable Source System defaults and published scan policy. Container rules can apply to contained Assets, so a Table and its Columns can receive the domain resolved for their namespace. Use that resolved domain wherever the operation relies on effective Asset governance.

Enterprise Shared Capability and Unassigned both have no effective Data Domain and convey different decisions. Shared describes enterprise scope. Unassigned indicates that no Data Domain was resolved for the Asset. Scan inclusion follows its own policy.

A governed Asset handover can move a Table and its contained Columns to a subdomain within the viewed branch. The operation records explicit assignments together and preserves Asset identity and Source System registration. Existing Data Product memberships, retained family claims, and Business Term mappings can block a move that would violate their exact-domain requirements.

## 5. Inherit a named Asset Data Owner through containment

A physical Asset can have a named Data Owner independently of its Data Domain. An explicit owner on the Asset takes precedence. Otherwise, Marketplace follows incoming physical containment relationships and uses the nearest assigned ancestor. For example, a Schema's Data Owner applies to its Tables and Columns unless a closer assignment takes precedence. A Table with its own owner supplies that owner to its Columns without an explicit assignment.

Ownership is resolved when read, preserving the original assignment date and identifying the Asset that supplies it. Marketplace does not copy the owner's assignment to descendants. Clearing an explicit owner restores inheritance if an applicable ancestor is assigned. If no ancestor has an owner, the Asset is unowned. Different owners at the same nearest depth produce an explicit conflict. Relationships other than containment convey no ownership.

## 6. Apply contribution policy within the exact boundary

Administrators can configure which subject groups accept contributions in each Data Domain. Groups are enabled by default, and child domains do not inherit their parent's feature restrictions. The contribution check applies alongside ordinary authority, including for administrators. Operations that move governed records across scopes check both sides where the workflow requires it.

An unavailable contribution capability preserves existing catalogue reads under their ordinary visibility rules. Private Glossaries and Collections retain their own read restrictions. Catalogue visibility, domain responsibility, and Asset ownership do not grant access to data in the external platform.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Functional scope | Each domain has an accountable owner. The hierarchy preserves distinct owners and exact-domain authority, including when a parent Owner maintains a child record. |
| Stewardship | Ownership transfer keeps the functional owner and responsibility in sync. Stewardship management and publication use the authority required for the exact domain. |
| Catalogue assignments | Data Products, Use Cases, Glossaries, and Collections each retain one accountable Data Domain. Cross-record links preserve those assignments. |
| Asset governance | Explicit assignments take precedence over inherited domain decisions. Shared and unassigned Assets remain distinguishable. Handover preserves identity and enforces existing exact-domain links. |
| Asset ownership | Schema ownership reaches Tables and Columns through containment. Closer assignments take precedence, equally near conflicting owners are visible, and clearing an override restores inheritance. |
| Contributions and reads | Subject settings apply to the exact domain and preserve permitted catalogue reads. Technical custody and source-data access follow their own rules. |
