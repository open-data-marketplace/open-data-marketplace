# Data Engineer responsibility

A Data Engineer is a backend software engineer who designs, builds and maintains systems and infrastructure that collect, store, clean and deliver data across an organization. In Marketplace, **Data Engineer** (`data_engineer`) grants Asset metadata maintenance, not access to underlying databases or infrastructure.

## Scope and restrictions

The chain is User → live Engineer or Custodian assignment → assigned Application Domain and all descendants → Source System's canonical `application_domain_id` → Assets. Neither parent, sibling nor unrelated domains are included. Sources without an Application Domain and Assets without a Source System remain outside these grants. Disabled users receive no responsibility-derived authority. Revocation takes effect on the next operation; independent Custodian or administrator permissions remain valid.

Engineers can create, update and archive Assets, maintain supported identity and business metadata fields, select a valid Asset type and Data Owner, maintain source-specific `metadata_json`, set configured attribute values, and manage relationships/custom lineage. Both existing and destination source scopes must be authorized for a move. Both endpoints of relationships and lineage must be authorized, including existing endpoints during edits/deletion and proposed mappings during bulk imports. Discovered source identity remains protected. Existing attribute values block an Asset type change. IDs, origin and audit/discovery timestamps stay system-managed. Existing source activity, owner, type and identity validation still applies.

## Assignment and UI

Open **Application domains → a domain → Responsibilities**. The existing contact panel also appears on Overview. The exact domain's canonical owner and administrators see **Add data engineer** and **Add data custodian**. The dialog selects an enabled user and explains metadata scope and the lack of underlying data access. Each role appears separately, can be filtered, and has its own removal confirmation. Engineers alone see contacts without assignment/removal controls. User profiles show both roles in Application Domain responsibilities, with links to this page.

For API compatibility, the existing `/application-domains/{domain_id}/custodians` route and `can_manage_custodians` capability name are retained:

- `GET` returns the owner separately and both technical roles in `assignments`.
- `POST` accepts `{ "user_id": 42, "role": "data_engineer" }`. Omitted `role` retains the existing `data_custodian` default. Owner assignment is forbidden in this contract. Creator identity comes from the authenticated actor.
- `GET /custodians/candidates?role=data_engineer&search=...` selects enabled users without that exact role in that exact domain. A current Custodian remains eligible for Engineer, and vice versa. Omitted role uses Custodian.
- `DELETE /custodians/{assignment_id}?role=data_engineer` removes that role only in the exact domain. Omitted role retains custody-only removal. Owner assignments cannot be removed here.

The role is an Application Domain responsibility, never a global platform role or Data Domain stewardship role. Assignment authority does not inherit from a parent-domain owner. Existing user eligibility, transaction locking, conflict responses and audit attribution are reused.

## Migration

`0102_data_engineer` follows the inspected single head `0101_external_applications`. It appends `data_engineer` to the MySQL enum without changing tables, existing enum ordering, uniqueness, assignment values or attribution. Existing Custodians are not converted. The downgrade checks for Engineer rows before DDL and refuses while any remain; removal must be an explicit authorized decision. No assignment is silently deleted or relabelled.
