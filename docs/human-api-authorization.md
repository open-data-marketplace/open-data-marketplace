# Human API authorization documentation

The full backend OpenAPI at `/openapi.json` and Swagger at `/docs` document the
human role, domain, ownership and workflow requirements for each supported human
operation. Shared application operations show the same human alternative in the
Developer portal. Authentication and authorization remain enforced by the
existing services; documentation does not grant access.

## Read an operation's rules

`x-access.alternatives` lists independent callers. The human alternative uses a
browser session, while application/Agent credentials retain their own grants and
scope. Credentials cannot combine these alternatives. Disabled human accounts
are refused by the existing authentication boundary.

Every operation admitting a human also has `x-human-authorization`:

| Field | Meaning |
| --- | --- |
| `rule` | The reviewed operation binding. |
| `actions` | Shared human permission-reference definitions: action name/label, role grants, conditional alternatives and context. |
| `domain_scope` | The governing resource/domain or personal record boundary. |
| `requirements` | Additional operation/field-dependent restrictions. |
| `human_approval` | Assigned-person decisions or explicit administrator overrides relevant to the operation. |
| `enforcement` | Reminder that the service policy is authoritative. |

Role grants are alternatives, subject to the action's scope and context.
Conditional entries describe contextual alternatives for the named role, such as
being the recorded requester or comment author; they are not unconditional role
grants. Requirements/context still apply after matching an alternative. An empty
`grants` list can be deliberate: ownership acknowledgements and ordinary Contract
decisions have no blanket administrator bypass. Field-dependent operations state
their narrower conditions explicitly rather than treating an ordinary edit grant
as permission to transfer ownership or approve publication.

Contract scope validation illustrates a conditional administrator right: initial
scope capture is requester-only, including for administrators; an administrator
can change eligible subsequent Product scope only after a revision exists. Its
structured `grants` list is empty so this cannot be mistaken for an unconditional
admin alternative.

`x-human-role-definitions` identifies platform, Data Domain and Application Domain
roles, and `x-human-authorization-version` identifies this metadata format.
Human action names are policy documentation identifiers, not application token
permissions or a new role system.

## Important distinctions

| Operation | Actual human boundary |
| --- | --- |
| `GET /business-terms/{term_id}` | Public Glossary content is readable to enabled Users. Private content also permits its Glossary owner, admin or governance in that exact Glossary domain. Imported meaning checks its source too. Term ownership alone is not private-Glossary read authority. |
| `GET /business-terms/{term_id}/working` | An editor GET: admin or exact-domain `steward`, `lead_data_steward` or `data_domain_owner`, with a working draft. Public read visibility and named ownership alone do not suffice. |
| `PUT /business-terms/{term_id}/working` | Draft management permits content edits; supplying any non-null `business_term_owner_id` additionally requires admin, even if unchanged. Native/active, hierarchy, concept-kind, contribution and current ETag checks still apply. Saving does not publish. |
| `POST /business-terms/{term_id}/working/publish` | Admin or exact-domain `lead_data_steward`/`data_domain_owner`; ordinary stewardship does not authorize publication. Existing Term revision/state/ETag rules remain enforced. |
| `PATCH /assets/{asset_id}` | Admin or `data_custodian`/`data_engineer` through the canonical Source's Application Domain branch. A named Data Owner or Data Domain stewardship alone does not grant technical maintenance. Source reassignment checks both endpoints. |
| `PATCH /source-systems/{system_id}` | Admin can configure the Source. Its canonical Application Domain Owner may change only the description within the owned branch, including descendants. The named Source Application Owner is not configuration authority. |
| `POST /data-products/{product_id}/acknowledge-ownership` | Only the named current/pending human Product Owner can acknowledge their own assignment; admin alone is insufficient. |
| `POST /data-use-contracts/{contract_id}/data-products/{data_product_id}/approve` | Only the Product approval owner copied at submission can make the ordinary pending decision. Current Product ownership or being an administrator is not a replacement for that assignment. |
| `POST /data-use-contracts/{contract_id}/data-products/{data_product_id}/admin-approve` | The separate administrator override approves with a recorded reason before implementation. It does not authorize rejection. |
| `POST /data-use-contracts/{contract_id}/revisions/validate` | A read-only POST still enforces requested-scope authority. Initial scope is requester-only while all approvals are pending; later Product-scope changes check the copied approver/admin and the original requested boundary. |
| `POST /data-use-contract-access-requests` | An enabled User can save their own review for an eligible Activity and Product selection. Saving does not submit a Contract or approve access. |
| `PUT /data-use-contract-access-requests/{review_id}` | Only its original requester can edit an unsubmitted review using the current request key. Stale/submitted drafts return 409; changed content rotates the confirmation key. Admin alone grants no edit authority. |
| `POST /data-use-contracts/{contract_id}/revisions/bundle-amendments` | Only the original requester can propose changed bundles for an effective approved Contract with no open review. Changed obligations return for approval while the previous effective revision remains in force. |
| `GET /tags/overview` | Enabled Users see active definitions; only administrators receive inactive definitions in this overview. Asset counts exclude archived Assets. The separate public projection counts only publicly visible Assets and Tags. |
| `PATCH /data-issues/{issue_id}` | Exact-domain governance or the original reporter during New/Triage. Issue participation/read access is a separate boundary; later remediation ownership does not imply verification or risk authority. |
| `POST /data-issues/{issue_id}/verify-and-close` | Admin or exact-domain Lead Data Steward/Data Domain Owner in the verification workflow. An action assignee or accountable remediation owner does not gain approval rights from that relationship alone. |
| `PATCH /comments/{identity}` | Only the author may edit readable text, including when another caller is admin. |
| `DELETE /comments/{identity}` | Target moderation authority is required even for the comment author. Deletion retains replies/history; it is not the author-only edit action. |
| `GET /glossaries/{glossary_id}/excel-imports/{import_id}` | Glossary management plus ownership of that staged upload, including for administrators. |
| `GET /source-systems/{system_id}/filter-groups/{group_id}/policies` | Admin sees history; an explicit member sees only the active configuration. Application Domain responsibility alone grants no Filter Group access. |

Data Domain governance is not inherited through parent/child domains. Canonical
parent-owner exceptions for Data Domain record maintenance do not extend to the
child's governed content or steward roster. Technical Asset custody and Source
operation can extend through Application Domain branches; Logical Model
maintenance instead checks its exact assigned Application Domain and does not
accept an Engineer role alone.

Catalogue ownership usually records accountability. Personal conversations,
favourites, staged imports, copied approval assignments and named acknowledgements
use explicit record identity. These exceptions are documented separately from
role grants. Contribution pauses, eligible lifecycle states, concurrency guards,
dependency checks and safe-stop exceptions remain in the existing services.

Human Term draft saves, publication, discard, archive and restore require the
current `If-Match` ETag from `GET /business-terms/{term_id}` or the preceding write.
Missing, malformed and stale headers return 428, 400 and
412 respectively. Publication targets the exact current revision. Human
publication/discard also applies pending relationship/Product-link work and its
contribution checks; application publication permits content only and rejects
pending proposals. The [application workflow guides](external-applications.md#practical-developer-guides)
explain the separate application grants, retry boundaries and human handoffs.

## Runtime decisions and maintenance

Use `/authorization/capabilities` and its domain/batch variants for the current
User's effective resource capabilities, and Issue `allowed_actions` for its
current lifecycle. Static documentation cannot evaluate a specific row's current
ownership, membership, visibility, feature settings or revision. Never use these
metadata fields as server authorization or infer new rights from a readable GET.

Definitions reuse `app/authorization/permission_reference.py`; exact handler
bindings are maintained in `human_operation_bindings.json`, with contextual
exceptions in `human_access_metadata.py`. These cover registered human handlers,
including aliases and shared caller routes. New/renamed human handlers and unknown
action IDs require review; there is no HTTP-method fallback. Coverage tests reject
missing and obsolete bindings and compare sensitive identity rules against the
existing policy predicates.

Full Swagger and the portal's shared caller panels retain human details. The
application-only OpenAPI export removes human policy metadata and regenerates
its access description from the application alternative, while preserving the
full source contract unchanged.
