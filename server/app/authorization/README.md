# Marketplace roles and domain responsibilities

The [human API authorization documentation](../../../docs/human-api-authorization.md)
connects these policies to each registered human HTTP operation. Full OpenAPI and
Swagger expose `x-human-authorization` with role grants, contextual ownership,
domain boundaries and named approvals. The reviewed handler manifest has no
verb-based fallback; existing service policy remains authoritative.

This document describes the authorization rules currently implemented by the
Marketplace API. It is both a business-readable guide and a policy checklist for
changes to authorization code. The server is authoritative: UI visibility and
the effective-capabilities endpoints help clients present the right controls,
but do not replace permission checks on API operations.

## Two separate dimensions of access

Every user has one **platform role**:

- `guest` is the default role for an authenticated Marketplace account.
- `admin` is the platform-wide administrator role.
- `central_data_steward` adds the dedicated Data Management Maturity oversight
  experience. It does not replace exact-domain catalogue responsibilities.

A user may also have one or more **domain responsibilities**, each attached to
one exact data domain:

- `steward`
- `lead_data_steward`
- `data_domain_owner`

Responsibilities add authority only in their assigned domain, except for the
explicit cross-domain actions described below. They are not inherited by child
or parent domains. A domain's `functional_owner_id` is its canonical owner
assignment and is synchronized with its `data_domain_owner` responsibility.

Use the following language precisely:

- **Owner metadata** (for example, the named owner of a glossary, Business
  Term, Data Product, Use Case, or technical Asset) identifies accountability;
  it does not by itself grant catalogue governance rights.
- **Domain functional owner** means the user assigned to
  `domain.functional_owner_id`. This assignment grants domain-record and
  Use Case authority as described below. It is not the same as owning a
  glossary, term, or product.
- An authenticated user can hold platform role `guest` and still have
  domain-specific responsibilities.

## Role summary

| Role or responsibility | Scope                 | What it allows                                                                                                                                                                                                                                                                                                                         |
| ---------------------- | --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Guest, by itself       | Marketplace-wide      | Use authenticated discovery and read operations allowed by each resource's visibility rules; submit a Data Use Contract for review; manage a request they submitted while it remains editable. A guest receives no catalogue write authority solely from this platform role.                                                           |
| Admin                  | Marketplace-wide      | Manage users and platform roles; create domains; manage domain records and responsibility assignments; govern catalogues across domains; publish/archive/restore Business Terms; administer technical metadata and Assets; certify or delete Data Products; and perform the explicitly supported Data Use Contract approval override.  |
| Steward                | Exact assigned domain | Create and manage Glossaries, Business Terms, and Data Products in that domain; manage Business Term relationships and Data Product links; create, edit, and manage Use Cases in that domain. Does not gain Business Term publish/archive/restore authority or domain-steward roster management from the steward responsibility alone. |
| Lead Data Steward      | Exact assigned domain | All Steward catalogue and Use Case authority; publish, archive, and restore Business Terms in that domain; manage that domain's Steward and Lead Data Steward assignments.                                                                                                                                                             |
| Data Domain Owner      | Exact assigned domain | All Steward catalogue and Use Case authority; publish, archive, and restore Business Terms in that domain; manage that domain's Steward and Lead Data Steward assignments; edit or delete the domain record.                                                                                                                           |

Data Custodians and Data Engineers additionally maintain Data Assets in their
assigned Application Domains and all descendants; this is independent of the
exact Data Domain responsibilities above. Canonical Application Domain Owners
operate saved Source scans in their owned branch; that ownership alone does not
grant Asset maintenance.

These are additive rules: a user may have several responsibilities, and their
effective authority is the union of the applicable grants. Admin authority is
global and does not require a domain responsibility.

## Rules by business operation

### Data Issues

- Any enabled signed-in person may report an issue. Its reporter, accountable owner,
  assigned action workers, and exact Data Domain governance team may read it;
  private subject visibility still applies to the whole issue and its counts.
- The reporter may edit descriptions and subjects during intake. Exact-domain
  Stewards, Lead Data Stewards and Data Domain Owners may triage and edit; the
  accountable owner and governance team manage remediation work.
- Only a Lead Data Steward, Data Domain Owner or administrator may assign issue
  accountability or verify remediation. Risk acceptance requires a Data Domain
  Owner or administrator. Existing Application Domain responsibilities suggest
  action assignees but do not confer Data Domain governance authority.
- Product reporting routes to the Product’s exact Data Domain and may leave category
  undecided until triage. An eligible Product owner or exact-domain responsibility
  holder may be suggested, without assigning confirmed ownership. URL evidence
  submitted at intake shares the issue and primary-subject transaction.
- Assignment is a persisted issue or action decision. Changing a responsibility
  roster does not silently change an existing assignment. Every mutation checks
  the issue version and records a timeline event in the same transaction.

| Current status | Command | Next status |
| --- | --- | --- |
| NEW | triage | TRIAGE |
| TRIAGE | plan | PLANNED |
| PLANNED | start | IN_PROGRESS |
| IN_PROGRESS | submit for verification | VERIFICATION |
| VERIFICATION | reject verification | IN_PROGRESS |
| VERIFICATION | verify and close | CLOSED (REMEDIATED) |
| NEW through VERIFICATION | close as duplicate, invalid or withdrawn | CLOSED |
| TRIAGE through VERIFICATION | accept risk | CLOSED (RISK_ACCEPTED) |
| CLOSED | reopen with reason | TRIAGE or IN_PROGRESS |

Blocking is a separate reason field and does not change lifecycle status.


### Users and domains

- User directory listing, owner search, profiles, and owned-entity lists require
  authentication. Shared directory and catalogue lookups return display identities.
  Personal email, account status, platform role and last sign-in on profiles are
  visible to the account holder and administrators. Administrators manage the full
  account directory through `/admin/users`.
- Only admins can create user records, manage other users, change platform
  roles, or manage users' domain responsibilities through user administration.
  Users may update their own basic account details.
- Only admins can create root domains. Functional owners can create direct subdomains.
- Admins or the functional owner of a domain or its immediate parent may edit or
  delete its record. Reparenting requires authority over the domain being moved.
  Transferring an existing domain's functional ownership requires an admin.
- The domain's functional owner, admins, and Lead Data Stewards assigned to
  that exact domain may manage its Steward and Lead Data Steward roster.
- A domain responsibility does not authorize managing another domain's roster.

### Glossaries, Business Terms, and Data Products

- A Steward, Lead Data Steward, Data Domain Owner, or admin may create and
  manage catalogue content in the resource's exact domain. For a Business
  Term, the relevant domain is the domain of its glossary.
- Moving a glossary or Data Product requires governance authority in both its
  current domain and the destination domain. Business Terms stay in their
  glossary.
- Business Term publication, archive, and restore are higher-impact governance
  decisions: only admins, Lead Data Stewards, and Data Domain Owners assigned
  to the term's exact domain may perform them. A Steward can edit the term and
  prepare its working revision but cannot publish, archive, or restore it.
- Data Product certification and deletion are admin-only. Domain
  responsibilities do not grant either action.
- Assigning or transferring ownership metadata is distinct from ordinary
  editing and is admin-only where the API exposes that capability.
- Glossary and term relationships follow the same exact-domain governance
  scope as their owning glossary or subject Business Term. Cross-domain
  relationship targets must still be readable; their domain does not grant
  authority over the target.

### Use Cases

- An admin, the functional owner of the Use Case's domain, or a user with any
  governance responsibility (`steward`, `lead_data_steward`, or
  `data_domain_owner`) in that exact domain may create or edit its Use Cases.
- A Use Case's named `use_case_owner_id` is metadata and does not grant edit
  authority by itself.
- A functional owner can manage Use Cases in their domain even without a
  domain-responsibility row. This is an explicit exception to the catalogue
  responsibility rule.

### Data Use Contracts

- Any authenticated user may submit a Data Use Contract.
- The requester and admins may edit the request only while every product
  approval is still pending and the contract is not implemented.
- Approval decisions are assigned to the Data Product Owner captured on each
  contract-product approval when the request is submitted. Only that
  snapshotted owner may approve or reject that product's pending approval.
- An admin may override a pending approval to **approved** with a recorded,
  non-blank reason. This override does not give admins a general reject action.
- Domain responsibilities, current product ownership changes, and ownership
  of another product in the same request do not change a snapshotted approval
  assignment. Implemented contracts cannot receive further approval decisions.

### Technical metadata and Assets

- Metamodel and Source System configuration remain admin-only, including source
  creation, connections, credentials, schedules, source-wide scan policies and assignments.
  Application Domain Owners may edit descriptions and initiate saved scans in
  their canonical owned domains and descendants, and observe scan history and
  progress. They cannot override scan scope, cancel scans or change configuration.
  NULL Application Domains remain administrator-only.
- Source management does not grant Data Asset custody. The `source_system` capability
  and management-options endpoint use current ownership and hierarchy; the managed
  Source System list filters before counting and pagination.
- Data Custodians and Data Engineers may create, edit, archive, assign ownership metadata and maintain
  attribute values for Data Assets through `Asset.source_system_id` →
  `SourceSystem.application_domain_id`. Exact assigned Application Domains and all
  descendants are included recursively without a depth limit. Parent and sibling
  domains, null Application Domains and Assets without sources are excluded.
- Reassignment checks both current and destination sources. Relationship writes check
  every current and proposed endpoint. An Asset Data Owner assignment grants no
  platform, source-system or Application Domain administration rights.
- Custodian assignments, source associations and parent links are read afresh for each
  operation. No cached responsibility list determines writes. The `data_asset`
  capability and per-source `manage_assets` capability expose these same rules.
- Custom lineage uses the same canonical Source System custody for every Asset and
  endpoint. Legacy lineage-scope rows never grant access to null or other-domain
  sources. Its administrator-only assignment endpoint updates the canonical source
  association as well as its compatibility record.
- Asset Data Owner metadata is not a domain responsibility and does not grant
  governance authority over a Data Product or its Assets.

## Authorization invariants for implementation and review

When adding or changing a protected operation, validate these points:

1. Enforce permission in the backend operation; never rely only on a hidden or
   disabled client control.
2. For glossary, Business Term, and Data Product governance, resolve the
   resource's actual domain and require an admin or a responsibility row for
   that exact domain. Do not authorize by resource owner, platform `guest`
   role, or ancestor/descendant domain.
3. For a move, check both the existing and destination domains.
4. Keep Business Term editing distinct from publishing, archiving, and
   restoring. The latter actions require admin, Lead Data Steward, or Data
   Domain Owner authority in the exact domain.
5. Preserve the explicit exceptions: functional owners can manage their domain
   record and its Use Cases; Leads can manage the roster in their exact domain;
   admins have global administration rights; and Data Use Contract approvals
   use requesters and snapshotted product owners, not domain responsibilities.
6. Treat owner fields as accountability metadata unless a specific policy
   explicitly grants an action based on that field.
7. Keep client controls aligned with server-computed effective capabilities,
   while treating the API policy as the source of truth.

## Policy source of truth

The HTTP route inventory checks that every FastAPI operation declares an entry
boundary or appears in the explicit pre-session list. It also checks that
`/api` aliases use the same handlers and dependencies. Operation-level tests
still need to verify which objects, fields and verbs each caller can access.
[HTTP boundary tests](../../tests/authorization/test_http_boundaries.py)

Catalogue and Markdown readers require sign-in by default in production. In
public mode, business meaning imported into a public Collection remains visible
only while its authoritative Glossary is also public. Independent Agents must
also be able to read the source within their own Data Domain. See the
[deployment disclosure policy](../../../docs/deployment.md#public-discovery-and-private-entry).

- [`policy.py`](./policy.py) defines shared role and resource policy predicates.
- [`domain_scope.py`](./domain_scope.py) defines the exact-domain governance
  and publication responsibility sets.
- [`capabilities.py`](./capabilities.py) maps those policies to client-facing
  effective capabilities.
- [`router.py`](./router.py) exposes authenticated capability lookup endpoints.
- Authorization regressions are covered by
  [`server/tests/authorization/test_authorization.py`](../../tests/authorization/test_authorization.py)
  and the resource-specific tests under `server/tests/`.

Update this document whenever a policy change alters the role matrix, an
exception, or the scope of a protected operation.

## Shared user and agent principals

External agents have their own identity and permissions. Administrators configure
**one domain**, a **Reader**, **Steward** or **Lead Data Steward** role, an enabled
state and an explicit tool allow-list under **Settings → Server settings → External agents**.
An issuing administrator manages the credential but does not lend their authority to it.

| Role | Responsibility and authority |
| --- | --- |
| Reader | Discover and read authorized metadata within the assigned domain using selected tools. |
| Steward | Reader capabilities and the existing domain catalogue maintenance rules, where a permitted tool supports those operations. |
| Lead Data Steward | Steward capabilities and the existing domain publication/roster rules, where a permitted tool supports those operations. |

All grants intersect: the credential and agent must be active, the tool/action must
be explicitly allowed, the record must fall within scope, and the role and existing
workflow rules must permit the operation. No grants means no tool access. Newly
introduced tools are denied until explicitly selected. There are currently nine
metadata read tools; assigning stewardship does not create write capabilities.

Domain assignments do not include child domains. Private-glossary ownership remains
a human exception. Assets inherit agent scope from their directly linked Data Product
and through containment to unassigned children; another domain’s explicit product
membership stops inheritance. Source systems and counts include only scoped Assets.
Lineage across domain boundaries is intentionally limited and marked as such.

Agents cannot become platform administrators, named human owners, contract requesters
or approval owners through domain roles. Access-request preparation/submission remains
human-only until verified delegation is implemented. When employee assistants later
act for a person, both the agent and that verified person must permit the operation.

Administrators can disable an agent immediately for subsequent invocations or rotate
its credential without changing its identity. Existing credentials require explicit
configuration after migration `0051_agent_authority`; they start disabled without a
domain or tool grants. Recent agent activity records who called which tool, its domain,
outcome, status and correlation reference without retaining secrets or metadata payloads.

Implementation: `principal.py` defines `Principal = User | AgentPrincipal`;
`authentication.py` resolves credentials with explicit-bearer precedence;
`domain_scope.py` and `policy.py` share exact-domain decisions. `agent_scope.py`
attaches request-local SQLAlchemy loader criteria during agent operations, including
aliased lineage endpoints, before counts and pagination. Personal User IDs are never
synthesized for agents. The MCP boundary enforces registered grants and persists audit
receipts even on denied authenticated tool attempts. Browser administration stays user-only.

Agent Asset visibility starts with explicit Product membership in the Agent's
exact Data Domain. It extends through `contains` edges until a child has an
explicit Product membership in another domain. That child and its subtree stay
outside the inherited branch. Explicit Product membership in the Agent's own
domain still establishes scope. A Source System is visible through at least one
visible Asset. A returned Asset relationship requires visibility of both
endpoints.

PostgreSQL computes this scope on Asset-bearing reads, deduplicating reachable
IDs across shared paths and cycles. There is no fixed count ceiling. Operational
bounds still apply through endpoint pagination and the configured database
statement timeout.


### Critical Data Elements

CDE scope is independent of the referenced Term's glossary domain. Every read and
write still requires that Term to be readable. Enterprise CDE writes are admin-only.
Domain CDE create/update/reactivate operations reuse exact-domain GOVERNANCE_ROLES;
approval and retirement reuse PUBLICATION_ROLES (Owner/Lead Steward or admin), as
with Business Term publication/archive. Named CDE Owner/Steward metadata does not
grant authority, nor do ancestor domains or Asset Custodian assignments. Reactivation
returns to PROPOSED and clears the old approval. See the [CDE backend contract](../../../docs/critical-data-elements.md)
for lifecycle, nullable-scope uniqueness, If-Match, endpoints and examples.

## Domain contribution policy and UI capabilities

The shared implementation lives in `contributions.py`; the closed subject/action
inventory is `contribution_catalogue.py`. Product write services now enforce this
policy through `app/data_products/contributions.py`, including human, engineer,
MCP/native-assistant publication, ownership acceptance and indirect Product
metadata/link writes. The interface now projects the policy through shared and
subject-specific capabilities. The remaining catalogue services and background coordinators now enforce the same
policy at their write boundaries. The existing configuration migration is
unchanged. See the [Product publication contract](../data_products/README.md#2-govern-contributions-through-the-accountable-data-domain).

A contribution requires **both** the operation's existing authorization and an
enabled group in its accountable Data Domain. There is no administrator bypass:
an authorized administrator can explicitly change feature scope first. Default
configuration is all enabled, independently for each exact domain; no parent or
child restriction is inherited. A nonexistent domain is not default configuration
and is refused. Application-only Logical Models, enterprise CDEs, and shared or
unassigned Assets retain existing authority where there is no Data Domain scope.
Do not infer a scope from the actor, current filter, Application Domain ID or
Source System default when a more specific persisted assignment exists.

### Subject and operation inventory

The executable inventory admits only the listed business actions for each subject.
It does not create new operations or grant rights to any actor. `read` and pure
`validate` are scope-neutral for every listed subject, but still require the
existing resource-specific read/validation permission.

| Group | Subjects and accountable scope | Restricted contributions |
| --- | --- | --- |
| Catalog foundation | Asset through explicit/effective assignment, lineage, scan materialization and Scan Policy through target Asset domains, and Tag and classification assignments through their targets | Creation, editing, import, ownership, relationships and scan allocation changes, as applicable |
| Glossary and business terms | Ordinary Glossary, Business Term through its Glossary, and general Term–Asset mappings | Glossary and term authoring, publishing, archival, imports and mappings |
| Delivery and consumption | Product, Use Case, Business Value and consumer Contract through the Use Case, and supplier approval through the Product | Creation, editing, publication, revisions, ownership, membership, approvals and deletion, as applicable |
| Business and logical modelling | Collections, Business Objects and Attributes, Logical Models, physical mappings and Critical Data Elements through their own designation scope | Model and concept authoring, import and publication, mappings and designation lifecycle |
| Data quality & remediation | Checks and results through the Asset, Business Rule through its own Data Domain, and Data Issue through its accountable Data Domain | Check configuration, result ingestion, Rule authoring and check links, Data Issue reporting and management, including independent MCP reporting and commenting |

`resource_contribution_scope` accepts service-loaded records and follows their
persisted parent links. `term_destination_scope` resolves a selected Glossary and
proposed Term kind. `term_asset_mapping_scope` classifies legacy physical mappings by the Term kind.
`resource_transition_scopes` returns current and proposed
scopes before the caller mutates the record. A plain `ContributionScope` is for a
validated creation destination, or an operation-specific accountable scope such
as a mapping or scan target. For authoring, the decision verifies that every non-null domain
exists. Reads and diagnostics retain their existing resource lookup rules. Batch operations must supply every affected scope, not just the first
record or the Source System's default domain.

References remain references: do not add the scopes of every readable Product,
Term or physical Asset selected in a form unless that operation actually changes
governed content in that scope. A Product can reference readable content in a
restricted domain without editing it. Contract authoring follows the consumer;
a supplier's approval independently follows the Product. A move or kind change
must check both the persisted and proposed scopes. In particular, removing a
Logical Model's Data Domain link does not erase its old scope from the decision.

### Explicit safe stops and exclusions

| Subject | Safe-stop exception, still requiring existing authorization |
| --- | --- |
| Catalog scan | Cancel an existing job |
| Contract supplier approval | Reject a pending approval |
| Term/Object/Attribute–Asset or logical mapping analysis | Decline a suggestion without accepting catalogue mappings |
| Private Catalog editor buffer | Clear only the independently verified actor-owned buffer |

For discard, callers must pass `private_draft=True` **only after** establishing
uploader/requester ownership, draft privacy and preservation of published/shared
content in their existing service. Without that proof discard is an ordinary
restricted write. Business Term working revisions and Scan Policy drafts are
shared governed work: they remain restricted even when a caller passes the
private-draft flag. Only the private Catalog editor buffer has that exception.
Calling a shared or published record a draft is not an exception. Deleting a draft Product/Rule/Model is likewise not a safe stop.
Do not combine cancel/reject with edited content or a new publication under one
safe-stop check; check each effect separately inside one transaction.

Ordinary catalogue deletion, retirement, restoration, approvals and issue closure
remain restricted writes. Operational measurements are not a silent exception:
new quality measurements require Quality & remediation, and materializing Assets
requires Catalogue foundation. Connection/credential maintenance, platform/domain
administration, personal favourites and discussions are outside this inventory;
retain their existing policies. Read-only AI investigation is distinct from
persisting an authoring analysis or accepting a mapping suggestion.

### Decision contract and later adapter integration

Existing role/ownership/token checks stay authoritative. Do not inject group
restrictions into generic role helpers used by reads. Callers supply the current
server-computed `authorized` result; this is never a request-body permission.
Disabled human accounts are refused even if a caller supplied true. Agent and
application identities retain their own token/domain/tool checks; this policy
does not infer authority from their names or domain assignments.

- `contribution_decision` returns an immutable Pydantic `ContributionDecision`:
  `allowed`, and an optional `ContributionDenial` with `code`, `message`, `action`,
  `group` and `domain_id`. Permission denial is evaluated before configuration
  lookup, without disclosing configuration or domain existence.
- `require_contribution` uses the same decision and raises HTTP 403 with that
  denial as structured `detail`. It does not commit, roll back, or write audit
  events. Existing write services retain transaction/audit ownership.
- The codes are `PERMISSION_REQUIRED`, `DOMAIN_CONTRIBUTION_DISABLED`, and
  `DOMAIN_SCOPE_UNAVAILABLE`. Invalid subject/action pairs or an empty list of
  scopes are programmer errors; they never default to permission granted.
- Capability previews do not lock. Write checks lock all affected permanent
  Domain rows in ID order, matching configuration saves even for missing override
  rows. Flags are read afresh as scalar columns in a separate statement after acquiring
  the locks, rather than from a stale statement snapshot or cached ORM state.
  The coordinating write service must keep that transaction open through commit,
  and lock/revalidate resource ownership before constructing the scopes.
- Creation/update services must not apply proposed domain/kind values before
  collecting source scopes. An existing application token's configured domain is
  authoritative for its Product creation destination.
- Pure diagnostic validation can remain available, but adapters must separately
  evaluate the intended write action and report `ready_to_publish=False` or its
  equivalent when denied. A POST that stages data or starts generation is not a
  pure diagnostic. Previously accepted jobs/import previews must recheck at their
  write/commit boundaries after settings changes.

Product write endpoints now return structured 403 denials, while publication
validation retains its existing schema and explains restrictions through warnings
and `ready_to_publish=False`. Interface adapters compose these decisions into
capability responses, with TypeScript contracts generated through OpenAPI.
Hidden buttons alone are never enforcement.


### Contribution actions in the interface

`effective_capabilities` establishes ordinary authority first, then narrows write capabilities using exact accountable scopes. `contribution_restriction` carries the shared denial explanation. Record capabilities resolve persisted accountability; editor context checks the proposed domain or Glossary too. Business Term kind changes check both existing and proposed groups. Global Create considers every eligible domain, independently of overview filters, while domain batches support filtered destination pickers. Missing configuration stays enabled with no parent inheritance.

Products also narrow publication-detail permissions. Issue `allowed_actions`, CDE permissions/options, Rule management-domain options, and Logical Model import/link/AI access projections apply their own subject groups. Discovery inventories, counts, search, YAML, quality and release evidence are unchanged. Direct Asset metadata and logical-mapping capabilities are independent sections, and logical destination searches exclude restricted models while retaining readable current links.

The client’s `useContributionAccess` refreshes permissions on focus, Settings notifications, every thirty seconds and before submission. These requests never reload editor values. Late responses cannot restore permission for an earlier destination. A denied or unavailable permission check blocks submission and leaves the draft available; re-enabling contributions restores submission without re-entering values. Dialogs and ownership acknowledgements retain the same rule. Settings use **Allow contributions** wording.

These projections are interface decisions, not a replacement for service authorization or atomic commit-time checks. Product writes already enforce the policy in shared services. The remaining subject services also enforce the policy at their transaction boundaries. Underlying Logical Model responsibility checks remain independent, preserving the basis for reviewed safe-stop exceptions such as declining existing mapping proposals.

Mapping proposal history uses separate read authority. Restricted contributions disable analysis and acceptance while retaining authorized decline of existing proposals. Asset relinking checks both the current Model scope and the proposed destination.


### Remaining write services and background work

Contribution checks now protect Glossaries and Collections; Terms, Objects and Attributes and shared working revisions; Use Cases and Business Values; consumer Contracts and supplier decisions; Rules; CDEs; Issues and their remediation work; quality checks and measurements; Logical Model imports/deletion and canonical mappings; Asset metadata, attributes, manual lineage, Tags and classifications. Existing role checks remain independent. Changing a served or working kind checks both business groups. Moving a Glossary checks its contained concepts and working kinds in both domains, with parent serialization against new concepts and kind changes.

Term working revisions and executable Scan Policy drafts are shared governed work: their discard remains restricted. An actor's private Catalog editor buffer can still be read and cleared under existing ownership checks; editing it is restricted. Contract rejection, mapping suggestion decline and scan cancellation retain their existing permissions. Clearing mapping analysis history is an ordinary contribution, not a decline exception.

Quality ingestion checks every affected Asset scope. Processing retained measurements into automatic Issues also checks the Issue's current domain, including an Issue routed elsewhere. The execution and automatic intake remain one transaction, so a denied downstream scope rolls back measurements and occurrences together. Retrying an already retained external execution does not create new measurements. Quality evidence and assessments remain readable; there is no blanket monitoring exception.

AI mapping queues check current groups before admission. Workers refresh requester and accountable records before each generation batch and after provider calls. A denied result is discarded and the job retains an explicit `authorization_changed` failure (or incomplete status after earlier completed batches), without new proposals or canonical links. Reviews recheck at acceptance. Declines preserve recorded proposals and normal authority.

Scan materialization collects old and resolved destination scopes for the entire atomic batch, including relationship endpoints, and checks them once before commit under sorted Domain locks. A restriction rolls back that batch and its checkpoint/counters; earlier batches and operational history remain. Missing reconciliation checks the affected scopes too. Optional lineage pages check their endpoints before committing and report `domain_contribution_disabled` diagnostics on denial. Discovery-only inventory remains operational evidence and does not materialize Assets. Platform deletion cannot bypass restrictions on the catalogue records and mappings it removes.

Scan Policy allocation edits, shared draft discard, publication and group-policy/delegation changes check retained and proposed domains. Direct Asset assignment changes check their old and resolved new domains. Connection and credential maintenance, personal favorites, discussions, domain/platform configuration without catalogue effects, semantic indexing and diagnostic reads keep their existing rules. No new schema is required for these enforcement adapters.

MCP and native assistant mutation failures expose the fixed `domain_contribution_disabled` outcome for authorized contribution denials, without echoing Domain identities or arbitrary exception details. Ordinary missing/forbidden resources retain their existing concealment. Logical import previews retain parsing evidence but do not issue a ready-to-import token when contributions are restricted. Genuine shared/unassigned Asset creation retains its reviewed authority; selecting a Source checks that Source’s actual default domain.
