# Roles and Responsibilities

[Marketplace guide](README.md) → Roles and Responsibilities

The marketplace separates account-wide access, business-domain responsibilities, named ownership and request-specific duties. These assignments identify who is accountable and which actions the application permits. One person can hold several assignments at the same time.

This guide describes the current application rules. Business responsibilities explain what people should look after; application permissions describe what they can actually do. Naming someone as an owner does not automatically grant every action associated with that subject.

Every account has exactly one platform role. Domain responsibilities and named ownership can be combined with either platform role, within the assignment rules described below.

## Read-only catalogue access

Every enabled, signed-in human user, including a Guest with no domain responsibilities or ownership, can discover and read catalogue metadata across domains, subject to private-glossary access:

| Catalogue content | Read behaviour for all signed-in users |
| --- | --- |
| Business Terms | Find and read draft and published terms, in Public glossaries; private terms require the glossary's read rights. The served definition is the published revision when one exists, otherwise the initial draft. |
| Glossaries | Public glossaries are open to all signed-in users. Private glossaries require ownership, exact-domain governance responsibility or administrator rights. |
| Data Products and Use Cases | Browse/search their metadata, detail pages, business context and associated contracts. |
| Data Use Contracts | Browse/search every submitted contract and read its purpose, justification, dates and approval progress, irrespective of requester or approver. |
| User details | Find people and open their profiles, responsibilities and ownership previews. Account-management actions remain administrative. |
| Data Assets and lineage | Discover technical metadata and inspect the represented, bounded table/column lineage and published term relationships across domains. This does not grant source-system data access. |

Private-glossary reads follow the exception below. Other ownership and governance assignments control **changes**, not catalogue read access. Editing, publication, deletion, contract decisions, account suspension and other administrative actions retain their existing server-side authorization. Connection secrets, account credentials, personal agent conversations and unsubmitted personal confirmation reviews are not shared catalogue records. Anonymous and disabled accounts cannot use authenticated catalogue endpoints. Independent agent credentials retain their configured tool grants and domain scope.

Pagination, explicit filters and lifecycle-specific views still apply equally to readers. **My requests** and **My tasks** are personal convenience views; they do not hide the shared contract catalogue. Published relationship graphs and the default semantic index represent published/eligible content; ordinary glossary browsing and keyword search also expose draft terms. Working-revision maintenance and unpublished revision history remain part of the governed authoring workflow.

Private glossaries and all their Business Terms are visible only to the Glossary Owner, administrators, or users assigned Steward, Lead Data Steward or Data Domain Owner in the glossary's exact domain. Responsibility in another or parent domain and Business Term ownership alone grant no private-glossary read access. Profile previews, search counts and relationships respect the same privacy rule. Business Term ownership alone does not reveal its private glossary. The shared semantic index contains only eligible published terms from Public glossaries; Public drafts remain discoverable through ordinary search.

## Understand the four kinds of assignment

| Kind                      | What it answers                                                      | Available assignments                                                                                                                                                               |
| ------------------------- | -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Platform role**         | What account-wide authority does this person have?                   | Guest or Administrator.                                                                                                                                                             |
| **Domain responsibility** | Which business area may this person help govern?                     | Data Steward, Lead Data Steward or Data Domain Owner, assigned to a specific domain.                                                                                                |
| **Named ownership**       | Who is accountable for this particular record or application?        | Glossary Owner, Business Term Owner, Data Product Owner, Use Case Owner, technical Data Owner or Application owner. The domain's Functional owner identifies its Data Domain Owner. |
| **Workflow duty**         | What may this person do for this particular request or conversation? | Contract requester, assigned product approval owner or conversation owner.                                                                                                          |

For example, a person may have the platform role **Guest**, be a **Lead Data Steward** in Customer and own a Data Product in Finance. Their Customer responsibility allows governance actions in Customer. Their Finance product ownership does not independently grant Finance editing authority. They can still receive a Finance contract approval if that product named them as owner when the request was submitted.

## Platform roles

### Guest: a signed-in marketplace user

Guest is the default platform role for an authenticated account. It does not mean an anonymous visitor, a trial account or an external business partner.

A Guest without additional responsibilities can:

- Browse the catalogue and read content permitted by its visibility rules, including Data Products, domains, Use Cases, technical assets and published relationship graphs.
- Read Public glossaries and their draft and published terms across domains. Private glossaries require the read rights below.
- Find and read draft as well as published Business Terms in readable glossaries through glossary browsing, term details and marketplace keyword search. Draft status alone never requires ownership or a domain responsibility; editing and publication have separate permissions.
- Use the authenticated people directory, profiles and owner-selection search.
- Submit a [Data Use Contract](data-use-contracts.md), track their own requests and exercise the requester rights described below.
- Use [Ask the Agent](agentic-chat.md) when configured, and manage their own conversations.
- Update their own basic account details.

Guest alone grants no catalogue maintenance authority. A Guest can nevertheless have domain responsibilities or an assigned contract approval; those grants are evaluated separately.

People who are not signed in do not have the authenticated catalogue and workflow permissions described here. Account registration, where available, creates a Guest account rather than administrator or stewardship authority.

### Administrator: platform-wide administration

Administrators manage the application's account-wide and technical capabilities. They can manage users, platform roles and domain responsibilities; create domains; govern catalogue content across domains; publish, archive and restore terms; manage technical assets and Source Systems; and certify or delete Data Products.

Open the profile dropdown → **Settings** for external-agent credentials, semantic services, domain statistics, the Audit log and the MCP log. The [Administrator Settings guide](administrator-settings.md) explains the sections, filters and pagination, with a screenshot of the MCP log.

Administrators can also read Data Use Contracts and use the explicit pending-approval override. That override approves an individual pending product association with a recorded reason. It does not grant a general right to reject on behalf of another owner or overwrite completed decisions.

Administration is not an exception to every workflow rule. Administrators cannot overwrite completed contract decisions, bypass the conditions for editing a submitted request or open someone else's agent conversation through the conversation API. They can manage their own chat history in the same way as other conversation owners.

## Domain responsibilities

Responsibilities apply to the **exact domain** in which they are assigned. A responsibility in a parent domain does not automatically extend to children, and a responsibility in one domain does not apply to a sibling domain.

### Data Steward

A Data Steward supports clear definitions, trustworthy descriptions, appropriate ownership information and consistent use of the domain's vocabulary. In the application, an assigned Steward can create and maintain its glossaries, Business Terms, Data Products and Use Cases, subject to the resource's visibility and lifecycle rules.

Stewards can prepare term definitions and relationship proposals in working drafts. Their responsibility alone does not permit publishing, archiving or restoring a Business Term, managing the domain's stewardship roster, certifying products or administering technical assets.

See [Business Terms](business-terms.md) for the distinction between preparing a revision and publishing it.

### Lead Data Steward

A Lead Data Steward coordinates data management work in the domain. They have the Steward's catalogue maintenance authority and can publish, archive and restore Business Terms in that domain.

They can add and remove Data Steward and Lead Data Steward assignments in their own domain's [Stewards section](data-domains.md#find-and-manage-stewards). This is a domain-specific roster capability, not permission to manage platform roles or every user's account.

The Lead responsibility does not grant authority to create domains, transfer named ownership, change Data Product certification or manage technical metadata.

### Data Domain Owner and Functional owner

The Data Domain Owner is accountable for the domain's end-to-end governance, quality and business value. The domain record's **Functional owner** identifies this person and is kept aligned with its Data Domain Owner responsibility.

The owner has the domain's catalogue maintenance and term-publication authority, can manage its stewardship assignments and can edit or delete the domain record. Domain deletion has extensive consequences for child domains and their business catalogue content; see [Data Domains](data-domains.md#removing-a-domain).

The Functional owner also has an explicit right to manage Use Cases in their domain. This rule applies even if the corresponding domain-responsibility row is absent. It is a specific exception, rather than a general rule that every named owner receives editing rights.

Only administrators can create domains or transfer functional ownership. The domain owner is displayed separately from its stewards and cannot be added or removed through the ordinary steward controls.

## Domain authority at a glance

In the table, **Yes** means the role or responsibility grants that action, subject to record visibility, lifecycle conditions and other operation-specific rules. Domain grants apply only to the assigned domain. **No** means that assignment alone does not grant the action; another assignment may still do so.

| Operation                                                           | Guest alone | Data Steward | Lead Data Steward | Data Domain Owner | Administrator |
| ------------------------------------------------------------------- | ----------- | ------------ | ----------------- | ----------------- | ------------- |
| Browse permitted catalogue content                                  | Yes         | Yes          | Yes               | Yes               | Yes           |
| Create or edit glossary content                                     | No          | Yes          | Yes               | Yes               | Yes           |
| Prepare Business Term revisions and relationships                   | No          | Yes          | Yes               | Yes               | Yes           |
| Publish, archive or restore a Business Term                         | No          | No           | Yes               | Yes               | Yes           |
| Create or edit a Data Product and maintain its asset links          | No          | Yes          | Yes               | Yes               | Yes           |
| Certify or delete a Data Product                                    | No          | No           | No                | No                | Yes           |
| Create or edit a Use Case                                           | No          | Yes          | Yes               | Yes               | Yes           |
| Manage domain Steward and Lead assignments                          | No          | No           | Yes               | Yes               | Yes           |
| Edit or delete the domain record                                    | No          | No           | No                | Yes               | Yes           |
| Create a domain                                                     | No          | No           | No                | No                | Yes           |
| Transfer named ownership through supported controls                 | No          | No           | No                | No                | Yes           |
| Maintain technical assets, Source Systems and technical definitions | No          | No           | No                | No                | Yes           |
| Manage other user accounts and platform roles                       | No          | No           | No                | No                | Yes           |
| Submit a Data Use Contract                                          | Yes         | Yes          | Yes               | Yes               | Yes           |

Creating and maintaining glossary content includes relationship-type management in its exact domain. A term relationship is governed through the source term's glossary, and its target must be readable. A product-to-term link follows the Business Term's revision and publication rules; product editing authority alone does not authorise management of a term in another domain.

## Named owners and their responsibilities

Named ownership helps consumers find the right person and makes accountability explicit. These assignments are not additional platform roles.

| Owner assignment                    | Business responsibility                                                                                          | What ownership alone permits                                                                                                         |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| **Glossary Owner**                  | Look after a collection's purpose, scope and shared vocabulary.                                                  | Read that glossary if Private. It does not independently grant editing or publication authority.                                     |
| **Business Term Owner**             | Take responsibility for the clarity and meaning of an individual concept.                                        | No independent term-editing or publication grant. Domain responsibility is required.                                                 |
| **Data Product Owner**              | Be the accountable contact for a product's description and intended use, and review assigned requests to use it. | No independent product-editing or certification grant. Contract approval authority is based on the owner captured for that approval. |
| **Use Case Owner**                  | Be accountable for the business scenario, objective and expected value.                                          | No independent Use Case-editing grant; all signed-in people already have contract read access.                                                    |
| **Data Owner of a technical asset** | Be accountable for the dataset or technical object's definition, quality and appropriate use.                    | No independent technical-maintenance or domain-governance grant. Administrators manage the assignment.                               |
| **Application owner**               | Be accountable for the Source System's application and its lifecycle.                                            | No independent permission to view administrator settings, rotate credentials or run scans.                                           |

A technical Data Owner can be assigned directly or inherited from a containing asset. Inheritance explains accountability; it does not pass editing rights down the technical hierarchy. Conflicting inherited owners require an administrator to resolve the assignment. See [Data Ownership](data-assets.md#review-data-ownership).

A person can own content outside their stewardship domain. An owned-content list or a name displayed on a page does not establish that the person may edit every listed record.

## Requesters and contract approval owners

### Contract requester

Any signed-in user may request one or more products for exactly one Use Case. The requester should explain the purpose, justification and requested period so each product owner can assess the intended use.

Requesters can read their own contracts and follow progress in **My requests**. The supported update rules let the requester or an administrator change purpose, justification and dates only while every product approval is pending and the contract is not Implemented. The Use Case and included products remain fixed. The current contract detail page does not provide an editing form for those changes.

Being the requester does not grant approval authority. It is possible for the same person also to be an assigned product approval owner, but that separate assignment is what permits the decision.

### Assigned product approval owner

When a request is submitted, the application records the responsible Data Product Owner for each included product. That stored assignment determines who may approve or reject the individual pending approval.

The assigned owner reviews the product, Use Case, purpose and justification through **My tasks**. Approval comments are optional; rejection needs a reason. Decisions are final in the supported workflow and cannot be overwritten.

Changing a product's current owner does not reassign historical approvals. Owning one product in a request does not authorise decisions for the other products. Domain responsibilities alone do not grant these approval decisions.

Every signed-in person can read contracts. Requester, approval-owner and administrator duties grant their specific workflow actions rather than exclusive visibility. A rejection keeps the overall contract Rejected even if another owner later approves a different pending association. Implemented contracts cannot receive further approval decisions.

See [Data Use Contracts](data-use-contracts.md) for the complete request and decision workflow.

## Identity providers and application authority

[OpenID Connect](oidc-authentication.md) supports sign-in through Microsoft Entra ID or Google. It establishes identity; it does not map provider groups or administrative roles to marketplace permissions. Automatically provisioned accounts start as Guest without domain responsibilities. Later sign-ins preserve assigned roles, ownership and suspension.

A matching email address does not merge a local and an SSO account. Administrators must assign responsibilities to the intended marketplace identity. Provider access alone does not authorise catalogue editing, contract approval or reactivation of a suspended account.

## Personal accounts and agent conversations

Users can maintain their own basic account details. Only administrators manage other accounts, platform roles and domain responsibilities through user administration. An administrator can assign domain responsibilities centrally, while authorised domain owners and Leads can manage their own domain's steward roster.

Administrators cannot delete their own account. Existing ownership or other retained references can also block deletion of another user; review and transfer the applicable assignments before removing the account. Deleting an account is different from removing one domain responsibility.

[Agent conversations](agentic-chat.md#conversation-history-and-stopping) belong to the signed-in conversation owner. They can restore or permanently delete their own chats. Sources are rechecked against current access and metadata; a saved conversation does not preserve a permanent right to an old source.

An AI agent or MCP client is not an extra human-user role. It operates under the authenticated principal and the permissions of the specific workflow. Asking the agent to “act as an administrator” does not confer administrator rights. Discovery tools do not edit catalogue records or approve contracts. The access-request tool can save a requester-owned review; submission needs explicit requester confirmation. Preparing a review is separate from approving its products.

Application operators may also provision services, monitor workers and diagnose deployment configuration. Those operational duties are not a third platform role stored in user accounts. Technical infrastructure access and application account permissions must be arranged separately.

For account-editing procedures, see [User Administration](user-administration.md). [Technical Catalogue Configuration](technical-catalogue-configuration.md) covers the shared definitions maintained by administrators.

## Assigning and changing responsibilities

Use the least scope that matches the work: a domain responsibility for domain governance, a named owner for accountability, or an administrator account for platform administration. These are working recommendations; the application does not automatically assess a person's job suitability.

Important assignment rules include:

- Non-administrators who are authorised to create glossaries, terms, products or Use Cases create them with themselves as named owner. Administrators can select another existing user.
- Only administrators can transfer named ownership where the API supports it. Domain editing permission does not by itself permit that transfer.
- Moving a glossary, Data Product or Use Case requires authority in both the current and destination domains. Business Terms keep their existing glossary identity.
- Data Domain ownership is kept separate from Steward and Lead assignments in the same domain. Transfer ownership through the appropriate administrator workflow rather than removing the owner as an ordinary steward.
- A user may hold multiple responsibilities across domains and may hold distinct stewardship roles where supported. Duplicate person, domain and role assignments are rejected.
- Removing a responsibility does not automatically transfer every product, term, technical asset or pending approval associated with the person. Review these assignments separately.

The account's **roles and responsibilities** information and the domain's **Stewards** section are useful places to check assignments. A newly missing control should prompt a check of the exact domain, role and current record state, rather than repeated attempts to save.

## Common situations

| Situation                                                             | Explanation and next step                                                                                                                           |
| --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| “My account says Guest, but I maintain definitions.”                  | Guest is the platform role. Your domain responsibility supplies the applicable catalogue authority.                                                 |
| “I own a Data Product but cannot edit it.”                            | Product ownership and domain governance are separate. Ask an administrator to check your responsibility in the product's exact domain.              |
| “I can draft a term but cannot publish it.”                           | A Data Steward can prepare the revision. A Lead, Data Domain Owner or administrator with the appropriate scope must publish it.                     |
| “I own a private glossary but cannot edit it.”                        | The owner and exact-domain governance team can read the private glossary. Editing still requires the appropriate domain responsibility or administrator role.           |
| “I am a Lead but cannot edit the domain itself.”                      | Lead responsibility permits roster management and catalogue work, not domain-record management. Work with the Functional owner or an administrator. |
| “I am responsible for a parent domain.”                               | Responsibilities do not automatically extend to its children. Check assignments in the actual content domain.                                       |
| “I became product owner but cannot see or decide an earlier request.” | Historical approvals keep the owner assigned at submission. The current owner change does not rewrite them.                                         |
| “I can see a catalogue record, so can I use its data?”                | Catalogue visibility is different from approval for a Use Case and technical access in the source platform. Follow the contract process.            |

The server enforces the rules even when a client control is hidden, visible or disabled incorrectly. Some authorised operations are available through APIs without a corresponding shortcut on a consumer page; the feature guides identify those interface limitations.

Return to the [Marketplace guide](README.md), [Data Domains](data-domains.md) or [Data Use Contracts](data-use-contracts.md). For implementation-level policy, see the [authorisation guide](../server/app/authorization/README.md), [shared rules](../server/app/authorization/policy.py) and [effective capabilities](../server/app/authorization/capabilities.py).

## External agent roles and responsibilities

External agents have their own identity and permissions. Administrators configure
**one domain**, a **Reader**, **Steward** or **Lead Data Steward** role, an enabled
state and an explicit tool allow-list under **Settings → External agents**.
An issuing administrator manages the credential but does not lend their authority to it.

| Role              | Responsibility and authority                                                                                               |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Reader            | Discover and read authorized metadata within the assigned domain using selected tools.                                     |
| Steward           | Reader capabilities and the existing domain catalogue maintenance rules, where a permitted tool supports those operations. |
| Lead Data Steward | Steward capabilities and the existing domain publication/roster rules, where a permitted tool supports those operations.   |

All grants intersect: the credential and agent must be active, the tool/action must
be explicitly allowed, the record must fall within scope, and the role and existing
workflow rules must permit the operation. No grants means no tool access. Newly
introduced tools are denied until explicitly selected. Metadata reads and request actions have separate explicit grants; assigning stewardship does not create write capabilities.

Personal MCP credentials retain the human caller's private-glossary restrictions in search, term details and governance reports. The independent-agent global grants below remain explicitly assigned exceptions.

Domain assignments do not include child domains. Private-glossary ownership remains
a human exception. Assets inherit agent scope from their directly linked Data Product
and through containment to unassigned children; another domain’s explicit product
membership stops inheritance. Source systems and counts include only scoped Assets.
Lineage across domain boundaries is intentionally limited and marked as such.

Agents cannot become platform administrators, named human owners or approval owners through domain roles. Explicit `request_data_product_access.prepare` and `request_data_product_access.submit` grants allow independent, agent-attributed requests within the assigned domain. Submission requires confirmation of the saved review and starts the existing product-owner approval workflow; it never provisions access. An agent acts as itself and never inherits a human requester identity.

Administrators can disable an agent immediately for subsequent invocations or rotate
its credential without changing its identity. Existing credentials require explicit
configuration after migration `0051_agent_authority`; they start disabled without a
domain or tool grants. Recent agent activity records who called which tool, its domain,
outcome, status and correlation reference without retaining secrets or metadata payloads.

### Global metadata discovery for agents and users

The read-only MCP tool `search_marketplace` is an explicit exception to agent domain
scoping. Once granted in administrator Settings, it discovers metadata summaries
across every domain, including private-glossary summaries and User display names and
usernames. Signed-in users receive the same discovery scope. The role and assigned
domain still govern other tools, details, lineage and writes. The new grant defaults
to denied for existing and newly configured agents. Discovery logs the authenticated
agent or User through the shared MCP invocation log.

The same global read exception also applies to the independently granted direct
metadata tools `get_business_term`, `get_use_case`, `get_asset` and `get_source_system`.
These can read known IDs in any domain, including private-glossary and unlinked Asset
metadata. They do not extend lineage, other existing detail tools or write authority.

`find_governance_gaps` is another individually granted global read. A Reader, Steward
or Lead Data Steward agent can find missing descriptions and missing Asset/Application
ownership across all domains, including private glossaries. The result is a
read-only inventory, not authorization to repair a record, reassign ownership or
approve access. Asset Data Owner inheritance remains effective for this check.


### Reading your own access-request status through MCP

`get_access_request_status` is read only and requester scoped. Every human role, including administrators and snapshotted approval owners, sees only Data Use Contracts they submitted. A domain role grants no additional request visibility. Independent agents need an explicit administrator Settings grant and never inherit their token issuer’s requests. Independent agents see only requests attributed to their stable agent ID, separately from human requester IDs. This tool changes no approval responsibilities or user detail/edit pages.

## Application Domain Data Engineers

A [Data Engineer](data-engineers.md) maintains Asset metadata and configured attribute values in assigned Application Domains and their descendants, through canonical Source System associations. This responsibility shares Data Custodian metadata permissions and can coexist with Custodian for the same user/domain. Assignment and removal require the exact domain's canonical owner or an administrator; no inherited assignment authority is introduced.

Engineers may create/update/archive Assets and maintain relationships/custom lineage when every endpoint is authorized. Existing discovered identity, source moves, type/attribute, validation and system-managed field restrictions remain in force. Engineers alone cannot manage Source System connections or schedules, transfer domain ownership, assign responsibilities, define technical types/attributes, govern Products or Terms, act as Data Owners/Stewards, approve contracts, or gain underlying data access. Issue-assignee and maturity responsibility rules keep their existing explicit roles. Open a domain's **Responsibilities** tab to assign, filter or remove either technical role; profiles display both separately.
