"""Reviewed human operation documentation, linked to the shared permission reference.

This module describes service-enforced rules. It never evaluates a caller or
grants authority, and its endpoint manifest deliberately has no verb-based fallback.
"""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.authorization.schemas import PermissionReferenceAction
from app.users.roles import ADMIN_ROLES, PLATFORM_ROLE_VALUES


class HumanOperationAccess(BaseModel):
    # Role grants and contextual alternatives retain the same meaning as the administrator's reference.
    model_config = ConfigDict(extra="forbid")
    rule: str
    actions: list[PermissionReferenceAction]
    domain_scope: str
    requirements: list[str] = Field(default_factory=list)
    human_approval: list[str] = Field(default_factory=list)
    enforcement: str = "Existing service authorization remains authoritative; these are documentation identifiers, not application token grants."


ACTIONS = {
    action.name: action
    for experience in PERMISSION_REFERENCE.experiences
    for action in experience.actions
}
ROLE_SCOPES = {role.id: role.scope for role in PERMISSION_REFERENCE.roles}
SIGNED_IN: list[str] = list(PLATFORM_ROLE_VALUES)
# These human Term writes deliberately return 428 from the service for a missing concurrency guard.
TERM_ETAG_WRITES = frozenset(
    {
        "save_working_revision",
        "publish_working_revision",
        "discard_working_revision",
        "archive_business_term",
        "restore_business_term",
    }
)


def contextual(
    name: str,
    label: str,
    context: str,
    *,
    admin: bool = False,
    owner: str | None = None,
) -> PermissionReferenceAction:
    # Ownership-only actions explicitly omit an administrator bypass unless the service has one.
    return PermissionReferenceAction(
        name=name,
        label=label,
        grants=list(ADMIN_ROLES) if admin else [] if owner else SIGNED_IN,
        conditions=dict.fromkeys(SIGNED_IN, owner) if owner else {},
        context=context,
    )


CUSTOM = {
    "@tag_overview": contextual(
        "human.tag_overview",
        "Browse Tag overview and readable Asset counts",
        "Any enabled signed-in User can browse active Tag definitions. Only administrators receive inactive definitions in this overview. Asset counts exclude archived Assets; public discovery applies its approved visibility population before counting and paging.",
    ),
    "@logical_options": contextual(
        "human.logical_options",
        "Inspect Logical Model import options",
        "Any enabled User may inspect their live can_import flag and eligible destinations. Choices require exact Data Domain governance or canonical ownership/data_custodian responsibility in the exact selected Application Domain; neither ancestor custody nor data_engineer alone qualifies. Disabled logical contributions remove affected destinations. A false flag or empty choices do not grant import authority.",
    ),
    "@rule_management_domains": contextual(
        "human.rule_management_domains",
        "Find manageable Rule domains",
        "Any enabled User may call this lookup. Admin receives eligible enabled domains; other Users receive only exact domains with steward, lead_data_steward or data_domain_owner responsibility and enabled Rule contributions. An empty list grants no Rule editing authority.",
    ),
    "@cde_options": contextual(
        "human.cde_options",
        "Find eligible CDE proposal scopes",
        "Any enabled User may inspect options. Data Domain choices are filtered by exact-domain governance and contribution availability; proposing an enterprise designation requires admin. Choices do not grant creation or approval authority.",
    ),
    "@product_predecessors": contextual(
        "human.product_predecessors",
        "Find eligible Product predecessors",
        "Any enabled User may call the bounded lookup. Results require admin or exact-domain lead_data_steward/data_domain_owner publication authority, an existing published release and no immediate successor. Eligibility filtering happens before totals and pagination; an empty page is permitted.",
    ),
    "@source_management_options": contextual(
        "human.source_management_options",
        "Inspect Source management options",
        "Any enabled User may inspect their live management flags and eligible Application Domain choices. Only admin receives can_create; non-administrators see only their owned Application Domain branches. Returning false or an empty list grants no Source configuration authority.",
    ),
    "@session": contextual(
        "human.session",
        "Enabled human session",
        "Any enabled signed-in User; no contributor role or named ownership is required.",
    ),
    "@admin": contextual(
        "human.administrator",
        "Platform administrator",
        "An enabled platform administrator (role admin) is required; domain responsibilities and named ownership do not substitute.",
        admin=True,
    ),
    "@catalogue": contextual(
        "human.catalogue_projection",
        "Read catalogue projection",
        "Any enabled signed-in User can read this endpoint's catalogue projection. Private Glossaries and their Terms require the Glossary owner, admin or exact-domain steward, lead_data_steward or data_domain_owner; referenced meaning also checks its source. Published logical/public projections retain their publication filters. Search and counts apply visibility before paging.",
    ),
    "@capability_preview": contextual(
        "human.capability_preview",
        "Preview own effective rights",
        "Any enabled User may inspect their own contextual capabilities. The endpoint does not authorize the described mutation or accept another caller's identity.",
    ),
    "@public_identity": contextual(
        "human.identity_projection",
        "Read public User identity and visible ownership",
        "Any enabled User can read compact User identities and the requested User's visible owned records. This does not expose private account fields or grant account management.",
    ),
    "@own_account": contextual(
        "human.own_account",
        "Read own account or save own preferences",
        "Uses the currently authenticated User; caller-supplied identity cannot select another account.",
        owner="Authenticated account holder",
    ),
    "@profile_projection": contextual(
        "human.profile_projection",
        "Read a User profile",
        "Every enabled User can read the public profile and visible ownership. Private account data is returned only to that account holder or an administrator.",
    ),
    "@owner_options": contextual(
        "human.owner_options",
        "Look up owner identities",
        "Any enabled User can search active owner options. Setting active=false to search disabled accounts requires role admin. Lookup grants no assignment or account-management authority.",
    ),
    "@profile_update": contextual(
        "human.profile_update",
        "Edit own profile or administer an account",
        "Self-editing never permits platform-role, account-status or responsibility changes: those are administrator-only. Local self-password changes require the current password; an enabled administrator can reset local passwords. SSO passwords remain with the identity provider. Self-disable and removing the final enabled administrator are prohibited.",
        admin=True,
        owner="The account holder, for permitted profile fields only",
    ),
    "@own_conversation": contextual(
        "human.own_conversation",
        "Manage own assistant conversation and evidence",
        "Conversation, evidence and continuation identifiers must belong to the authenticated User; administrators do not inherit another person's conversation. Referenced catalogue evidence is rechecked for current visibility. Creating/listing/clearing chats is scoped to the current account.",
        owner="Conversation or investigation owner",
    ),
    "@own_favorites": contextual(
        "human.own_favorites",
        "Manage own Product favourites",
        "The current account owns the favourite collection. Reads and additions retain Product visibility; no administrator override selects another account.",
        owner="Authenticated account holder",
    ),
    "@own_maturity_investigation": contextual(
        "human.own_maturity_investigation",
        "Use own Maturity investigation",
        "Platform role admin or central_data_steward is required AND the conversation/evidence belongs to the current User. An administrator cannot read another User's investigation.",
        owner="Investigation owner with admin or central_data_steward platform role",
    ),
    "@own_ownership_tasks": contextual(
        "human.own_ownership_tasks",
        "Read own Product ownership tasks",
        "Only tasks assigned to the current or pending named Product Owner are returned. Administrator status does not select another person's tasks.",
        owner="Named current or pending Product Owner",
    ),
    "@domain_create": contextual(
        "human.domain_create",
        "Create a Data Domain or direct child",
        "Creating a root requires admin. Creating a direct child also permits the parent's canonical functional_owner_id, regardless of platform role. The initial owner can be chosen at creation; hierarchy depth and cycle rules still apply.",
        admin=True,
        owner="Canonical functional owner of the selected parent, for direct-child creation only",
    ),
    "@domain_update": contextual(
        "human.domain_update",
        "Maintain a Data Domain record",
        "Ordinary record maintenance permits the canonical owner of the record or its immediate parent. Reparenting requires admin or ownership of the moved domain itself; parent ownership is insufficient. Changing an existing functional_owner_id requires admin and synchronizes its responsibility assignment.",
        admin=True,
        owner="Canonical owner of this Data Domain or its immediate parent, subject to field restrictions",
    ),
    "@application_domain_update": contextual(
        "human.application_domain_update",
        "Maintain an Application Domain record",
        "Canonical ownership of this exact Application Domain permits ordinary metadata and eligible reparenting, not independent ownership of a child record. Transferring application_domain_owner_id requires admin. Hierarchy depth/cycle checks remain enforced.",
        admin=True,
        owner="Canonical owner of this exact Application Domain",
    ),
    "@issue_lookup": contextual(
        "human.issue_lookup",
        "Look up Issue intake options",
        "Any enabled User can obtain reporting options and current responsibility candidates. Referenced Product/domain identities and readable subjects are validated; these options do not grant Issue participation, assignment or lifecycle authority.",
    ),
    "@mapping_access": contextual(
        "human.mapping_access",
        "Inspect own mapping capabilities",
        "Any enabled User can inspect capability flags for a published Logical Data Model. Returning can_manage=false is not authorization to read stored analyses or change mappings.",
    ),
    "@filter_history": contextual(
        "human.filter_history",
        "Read allowed Filter Group versions",
        "Admin can read all versions. An explicitly assigned group member can read only the group's active version; Application Domain ownership alone grants no membership. Source/group association and deletion checks conceal unrelated groups.",
        admin=True,
        owner="Explicit Filter Group member, for the current active configuration only",
    ),
    "@comment_create": contextual(
        "human.comment_create",
        "Discuss a readable record",
        "Any enabled User may comment on a supported readable record. Private Glossary/Term visibility and Issue participation still apply. The authenticated User is the author; a caller cannot choose another author. Target-specific discussion and contribution rules are enforced.",
    ),
    "@comment_delete": contextual(
        "human.comment_delete",
        "Moderate a target's discussion",
        "Deletion requires target moderation even for the comment author: admin or exact-domain governance for Terms/Products; Use Cases also accept their Data Domain functional owner; Assets accept technical custody or effective-domain governance; enterprise CDEs require admin; Issue moderation accepts exact-domain governance or its accountable owner. Authorship permits editing one's own readable text, not deletion without moderation. Administrators cannot edit someone else's text. Replies and immutable history are retained.",
        owner="Authorized moderator for that specific target",
    ),
    "@reference_targets": contextual(
        "human.reference_targets",
        "Find eligible destination Collections",
        "Any enabled User may inspect targets for readable source meaning. The returned destinations are filtered to Collections the caller can govern; no management responsibility in the source Glossary is required merely to browse. Import still rechecks source visibility, destination management and contributions.",
    ),
    "@contract_revision_validate": contextual(
        "human.contract_revision_validate",
        "Validate a proposed Contract scope",
        "Validation is read-only but enforces the same scope authority as persistence. Initial scope capture permits only the original requester while the Contract is proposed and all approvals are pending, with no administrator bypass. Once a revision exists, an assigned copied Product approval owner or admin can change only eligible pending/approved Product scope on a proposed Contract. Shared terms cannot change and the projection cannot expand beyond the original request.",
        owner="Original requester for initial scope; assigned approval owner or admin for eligible subsequent Product scope only",
    ),
}


# Field-dependent operations reuse the governing action and describe additional authority explicitly.
VARIANTS = {
    "@glossary_update": (
        "can_manage_glossary",
        "Changing the owner requires admin. Moving the Glossary requires governance in both existing and proposed Data Domains, and checks all contained served/working concept kinds and their contribution scopes. Ownership metadata alone does not grant management.",
    ),
    "@product_update": (
        "can_manage_data_product",
        "Changing the Product Owner or certification requires admin. A Data Domain move requires governance in both domains. Declaration-managed edits that produce a published release require exact-domain lead_data_steward or data_domain_owner, or admin, plus acknowledgement and valid publication state. Merely being the Product Owner grants no catalogue edit right.",
    ),
    "@use_case_update": (
        "can_manage_use_case",
        "Changing Use Case ownership requires admin. Moving the record requires editing authority in both current and destination Data Domains. A canonical Data Domain functional owner can edit without a responsibility row; the named Use Case Owner alone cannot.",
    ),
    "@asset_update": (
        "can_manage_data_asset",
        "Changing Source requires maintenance authority for both current and proposed Sources; discovered identity and Manual Source rules can prohibit reassignment. The named Data Owner and Data Domain stewardship alone do not grant technical maintenance. Domain reassignment uses the separate administrator-reviewed move workflow.",
    ),
    "@source_update": (
        "can_edit_source_system_description",
        "A canonical Application Domain Owner may change only the description for Sources in their owned branch, including descendants. All other Source-wide configuration, ownership/domain assignment and scan-mode changes require admin. The Source's named Application Owner grants no independent authority.",
    ),
    "@lineage_write": (
        "can_publish_data_asset_custom_lineage",
        "Validate/publish requires maintenance authority on every changed Asset endpoint through its canonical Source. Read-only templates/capability previews confer no write authority. Import signatures, duplicate/conflict rules and contribution settings apply; changing Source lineage scope is separately admin-only.",
    ),
    "@logical_import": (
        "can_create_logical_data_model",
        "Importing a new model requires authority over every selected Data Domain/Application Domain. Updating an existing model additionally checks current/replacement scope assignments; either assigned team can maintain contents. Confirm a signed current preview; destructive removals require confirmation and retained references may block them. Options expose only eligible destinations.",
    ),
    "@logical_links": (
        "can_manage_logical_data_model_mappings",
        "The model must be published and the caller must have model maintenance authority. Business and physical link modes enforce their level/type, current target visibility and contribution scopes; reading the editor/options also requires maintenance authority.",
    ),
}


def _load_bindings() -> dict[tuple[str, str], str]:
    # Exact handler bindings make new or renamed operations require an explicit documentation review.
    data = json.loads(
        Path(__file__).with_name("human_operation_bindings.json").read_text()
    )
    result = {}
    for module, rules in data.items():
        for rule, functions in rules.items():
            if rule not in ACTIONS and rule not in CUSTOM and rule not in VARIANTS:
                raise ValueError(f"Unknown human authorization rule: {rule}")
            for function in functions:
                key = (module, function)
                if key in result:
                    raise ValueError(f"Duplicate human operation binding: {key}")
                result[key] = rule
    return result


BINDINGS = _load_bindings()


def domain_scope(module: str, action: str) -> str:
    # Human scope follows the resource policy, never an application's token domain or overview filter.
    definition = ACTIONS.get(action) or CUSTOM.get(action)
    if (
        definition is not None
        and definition.grants == list(ADMIN_ROLES)
        and not definition.conditions
    ):
        return "Platform-wide administrator (role admin). Domain responsibility or named ownership is not a substitute. Administrator authority does not bypass the operation's workflow, contribution, visibility or dependency constraints."
    if definition is not None and "guest" in definition.grants:
        return "No contributor role or named ownership is required merely to call this human projection/lookup. Returned records and eligible choices retain the visibility and record-context constraints below; a domain filter grants no authority."
    if (
        ".business_terms." in module
        or ".glossaries." in module
        or ".relationships." in module
        or ".taxonomy." in module
    ):
        return "The Term's owning Glossary or the selected destination Glossary Data Domain. Data Domain responsibilities are exact, with no parent/child inheritance. Private/read-reference visibility checks include each source Glossary. Catalogue owner metadata is not editing authority."
    if ".data_issues." in module:
        return "The Issue's exact accountable Data Domain. Visibility additionally requires administrator, reporter, accountable owner, exact-domain governance or named action assignee, and excludes protected Glossary/Term subjects the caller cannot read. Workflow rights are checked independently of participation."
    if (
        ".assets." in module
        or ".source_systems." in module
        or ".unity_catalog." in module
        or ".soda." in module
    ):
        return "Administrator authority is platform-wide. Technical Asset custody uses data_custodian/data_engineer assignments in the Source's canonical Application Domain and descendants; Source operation uses canonical Application Domain ownership and descendants. Neither confers Source configuration rights. Filter Groups use explicit membership, not branch responsibility. Named Asset/Source ownership is not a substitute."
    if ".data_quality." in module:
        return "Reads follow catalogue visibility. Check maintenance accepts admin, governance in the Asset's exact effective Data Domain, or data_custodian/data_engineer custody through its Source's Application Domain branch. Human ingestion/execution updates are administrator-only."
    if ".data_products." in module:
        return "The Product's persisted Data Domain, or the exact proposed destination for creation/publication. Governance/publication responsibilities do not inherit through Data Domain hierarchies. Named Product ownership only authorizes the explicitly documented ownership/review actions."
    if ".data_use_contracts." in module:
        return "The persisted Contract, requested Activity and assigned Product approval scope. The original requester and the Product Owner copied at submission are independent identities; domain governance and current Product ownership do not replace the recorded approver."
    if ".use_cases." in module or ".business_values." in module:
        return "The Use Case's exact Data Domain, including its canonical functional owner; a move checks both domains. An Activity or Business Value inherits the parent Use Case boundary. The named Use Case Owner alone grants no editing authority."
    if ".logical_data_models." in module:
        return "The model's assigned Data Domain and exact Application Domain. Model maintenance accepts governance in its exact Data Domain OR the canonical owner/data_custodian of its exact assigned Application Domain; ancestor custody and data_engineer alone do not qualify. Imports changing assignments and deletions check every required current/proposed scope."
    if ".business_rules." in module:
        return "The Rule's exact governing Data Domain. Version/domain moves check current and destination scope; draft deletion checks every historical governing domain. Read access crosses Data Domains for enabled Users. Accountability metadata does not grant management."
    if ".critical_data_elements." in module:
        return "The designation's exact Data Domain, or admin for an enterprise designation; read access follows its referenced Term/Glossary. Publication-like approval/retirement uses lead_data_steward/data_domain_owner or admin, not ordinary stewardship."
    if ".domains." in module or ".application_domains." in module:
        return "Canonical ownership of the selected domain and the explicitly stated immediate-parent/branch exception. Data Domain responsibilities do not inherit. Application Domain record ownership is exact even where Source operation/custody extends down a branch."
    return "The requested visible record, authenticated account or explicitly assigned workflow scope. Platform administrator roles are global; contextual ownership/membership remains record-specific."


def operation_access(
    module: str, function: str, method: str, path: str
) -> HumanOperationAccess:
    # Resolve documentation only after the actual route dependency has admitted a human caller alternative.
    rule = BINDINGS.get((module, function))
    if rule is None:
        raise RuntimeError(
            f"Missing reviewed human authorization: {method} {path} ({module}.{function})"
        )
    requirements = [
        "An enabled User authenticated by the browser session is required. Human policy identifiers are not External application or Agent token grants."
    ]
    if rule in VARIANTS:
        code, note = VARIANTS[rule]
        actions = [ACTIONS[code]]
        requirements.append(note)
    else:
        actions = [CUSTOM[rule] if rule in CUSTOM else ACTIONS[rule]]
    # Domain responsibilities never become platform-wide rights merely because a role code is listed.
    if any(
        ROLE_SCOPES[role] == "data_domain"
        for action in actions
        for role in action.grants
    ):
        requirements.append(
            "Data Domain role grants apply only in the exact governing domain, without parent/child inheritance. Explicit canonical-parent ownership exceptions are record-management rules, not inherited catalogue governance."
        )
    # Explicit safe-stop operations preserve their existing authority while contributions are paused.
    if (
        function == "decline"
        and ".ai_mapping." in module
        or function == "decline"
        and ".collection_mapping." in module
    ):
        requirements.append(
            "Declining an existing suggestion retains its normal review authority even when new contributions are paused; it does not accept or materialize a mapping."
        )
    if module == "app.business_terms.router":
        if function == "create_business_term":
            requirements.append(
                "Non-administrators can assign only themselves as the initial human Term Owner. The selected Glossary must be readable/manageable; publication additionally requires publication authority."
            )
        if function == "read_working_revision":
            requirements.append(
                "This editor GET requires Term management, not merely public/owner read visibility. A separate working draft must exist."
            )
        if function == "save_working_revision":
            requirements.append(
                "Supplying a non-null business_term_owner_id requires admin, even when it names the current owner. Ordinary draft management alone does not permit owner assignment. Content edits require a native, active Term; parent and concept-kind changes additionally validate the Glossary hierarchy, references and affected contribution scopes. Saving never publishes the draft."
            )
        if function in TERM_ETAG_WRITES:
            requirements.append(
                "Supply the current Term If-Match ETag: absent returns 428, malformed returns 400 and stale returns 412. Publication must identify the exact current working revision; human publication/discard also checks pending Product-link contributions and applies relationship proposals in the same transaction."
            )
        if function in {
            "read_term_revision",
            "compare_term_revision",
            "list_term_revisions",
        }:
            requirements.append(
                "Non-managers can read only published revision evidence; working/private draft revision access requires Term management."
            )
    if module == "app.data_use_contracts.router" and function == "save_access_request":
        requirements.append(
            "Saving prepares a durable review owned by this requester; it does not submit a Contract or approve access. The request key identifies retries, and Product releases, eligible Activity and reviewed scope are validated before saving."
        )
    if (
        module == "app.data_use_contracts.router"
        and function == "update_access_request"
    ):
        requirements.append(
            "Only the original review requester can edit an unsubmitted draft, including when the caller is an administrator. Supply its current request key; submitted or stale drafts return 409. Complete saved scope decisions must be retained, and changed content rotates the confirmation key."
        )
    if module == "app.assets.router" and function == "read_data_asset_for_edit":
        requirements.append(
            "Despite the edit URL, this GET is a readable Asset projection with capability flags; technical custody is required for the PATCH, not for merely reading this projection."
        )
    if module == "app.assets.router" and function == "read_asset_lineage":
        requirements.append(
            "Enabled humans can request persisted lineage or the existing optional Databricks provider for eligible Unity table/view roots. This does not disclose credentials or grant Source configuration rights; application and public graph endpoints retain their separate persisted-only contracts."
        )
    if module == "app.source_systems.operations_router" and function == "request_sync":
        requirements.append(
            "Branch owners use the saved scan configuration. Scope overrides and Soda scans require admin; Manual Sources cannot run scans."
        )
    if module == "app.source_systems.catalog_router" and function in {
        "editor",
        "save_editor",
    }:
        requirements.append(
            "The Catalog editor buffer is private to the current User even when the caller is an administrator; source-wide policy authority does not select another person's buffer."
        )
    if module == "app.glossaries.excel.router" and function not in {
        "export_excel",
        "template_excel",
        "import_options",
    }:
        requirements.append(
            "The staged import must belong to the current uploader, including for administrators; source Glossary identity, expiry and row versions are rechecked."
        )
    if (
        module.startswith("app.data_issues.")
        and method not in {"GET", "HEAD"}
        and function != "validate_issue_context"
    ):
        requirements.append(
            "Issue contributions must be enabled. Existing Issue/action expected_version guards and command-specific lifecycle prerequisites still apply; participation alone does not authorize an edit or decision."
        )
    # Named decisions do not acquire an administrator bypass from a more general editing role.
    approval = []
    action = actions[0].name
    if module == "app.data_products.router" and function in {
        "create_data_product",
        "create_ui_data_product",
    }:
        requirements.append(
            "Non-administrators may nominate only themselves as the initial Product Owner; certification requires admin. Supplying a predecessor delegates to the successor workflow and its publication authority. A published result additionally requires linked Assets, owner acknowledgement and the publication workflow's exact-domain publication authority."
        )
    if action == "can_acknowledge_data_product_ownership":
        approval.append(
            "Only the named current or pending Product Owner can acknowledge their own assignment; admin alone is insufficient."
        )
    elif action in {
        "can_create_data_product_publication_draft",
        "can_propose_data_product_successor",
        "can_publish_data_product",
    }:
        approval.append(
            "The assigned human Product Owner must acknowledge ownership before a release can publish; publication roles cannot acknowledge for that person."
        )
    elif action == "can_decide_data_use_contract_approval":
        approval.append(
            "Only the Product approval owner copied at submission can make the ordinary pending decision, including for administrators. Rejection needs a reason. The explicit administrator-approve endpoint is a different operation and does not authorize rejection."
        )
    elif action == "can_override_data_use_contract_approval":
        approval.append(
            "An enabled administrator may explicitly approve a pending assignment with a recorded reason before implementation; this is not authority to reject."
        )
    elif action in {
        "can_submit_data_use_contract",
        "can_confirm_data_use_contract_request_review",
        "can_submit_data_use_contract_amendment",
    }:
        approval.append(
            "Submitting or confirming a request does not approve it. The recorded Product approval owners decide the submitted scope before implementation."
        )
    return HumanOperationAccess(
        rule=rule,
        actions=actions,
        domain_scope=domain_scope(module, rule),
        requirements=requirements,
        human_approval=approval,
    )


def access_conditions(access: HumanOperationAccess) -> list[str]:
    # Render the same structured role alternatives in Swagger and the existing developer-reference conditions.
    conditions = list(access.requirements)
    for action in access.actions:
        grants = (
            ", ".join(f"{role} ({ROLE_SCOPES[role]})" for role in action.grants)
            or "none"
        )
        conditional = (
            "; ".join(
                f"{role}: {condition}" for role, condition in action.conditions.items()
            )
            or "none"
        )
        conditions.append(
            f"{action.label} [{action.name}]. Role-grant alternatives: {grants}. Conditional alternatives: {conditional}."
        )
        if action.context:
            conditions.append(action.context)
    return conditions
