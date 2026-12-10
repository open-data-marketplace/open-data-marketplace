"""Read-only reference for human role grants and contextual authorization."""

from collections.abc import Sequence

from app.application_domains.responsibility import (
    APPLICATION_OWNER_LABEL,
    ASSET_METADATA_ROLES,
)
from app.application_domains.responsibility import (
    ROLE_LABELS as APPLICATION_ROLE_LABELS,
)
from app.authorization.domain_scope import GOVERNANCE_ROLES, PUBLICATION_ROLES
from app.authorization.schemas import (
    PermissionReference,
    PermissionReferenceAction,
    PermissionReferenceAgentRole,
    PermissionReferenceApplicationAction,
    PermissionReferenceExperience,
    PermissionReferenceRole,
)
from app.data_issues.authorization import (
    DATA_ISSUE_PARTICIPATION_ROLES,
    DATA_ISSUE_PERMISSION_ROLES,
    DataIssuePermission,
)
from app.external_agents.permissions import DATA_QUALITY_INGEST_PERMISSION
from app.external_applications.service import PUBLICATION_PERMISSIONS
from app.users.domain_responsibility import ROLE_LABELS
from app.users.roles import ADMIN_ROLES, MATURITY_ROLES, PLATFORM_ROLE_LABELS

DATA_DOMAIN_OWNERSHIP = (*ADMIN_ROLES, "data_domain_owner")
DATA_DOMAIN_ROSTER = (*DATA_DOMAIN_OWNERSHIP, "lead_data_steward")
CATALOGUE = (*ADMIN_ROLES, *GOVERNANCE_ROLES)
PUBLICATION = (*ADMIN_ROLES, *PUBLICATION_ROLES)
ASSET_METADATA = (*ADMIN_ROLES, *ASSET_METADATA_ROLES)
DATA_QUALITY_CHECK_MANAGEMENT = (*CATALOGUE, *ASSET_METADATA_ROLES)
LOGICAL_MODEL_MANAGEMENT = (*CATALOGUE, "application_domain_owner", "data_custodian")
APPLICATION_DOMAIN_MANAGEMENT = (*ADMIN_ROLES, "application_domain_owner")
FILTER_GROUP_MEMBERSHIP: dict[str, str] = dict.fromkeys(
    (
        "guest",
        "central_data_steward",
        *GOVERNANCE_ROLES,
        *APPLICATION_ROLE_LABELS,
        "application_owner",
    ),
    "Filter Group member",
)
SIGNED_IN = tuple(PLATFORM_ROLE_LABELS)
GLOSSARY_READ = {"guest": "Public glossary", "central_data_steward": "Public glossary"}
GLOSSARY_CONTEXT = "The glossary owner can also read a private glossary."


def action(
    name: str,
    label: str,
    grants: Sequence[str] = ADMIN_ROLES,
    *,
    conditions: dict[str, str] | None = None,
    context: str | None = None,
) -> PermissionReferenceAction:
    # Context describes rights derived from a record, assignment or lifecycle state.
    return PermissionReferenceAction(
        name=name,
        label=label,
        grants=list(grants),
        conditions=conditions or {},
        context=context,
    )


def experience(
    label: str, *actions: PermissionReferenceAction, scope_note: str | None = None
) -> PermissionReferenceExperience:
    # Keep Business Terms first so the overview opens on the example used in the design.
    return PermissionReferenceExperience(
        label=label, actions=list(actions), scope_note=scope_note
    )


def data_issue_conditions(label: str) -> dict[str, str]:
    # Enabled members can gain these rights through their relationship to a specific issue.
    return dict.fromkeys(("guest", "central_data_steward"), label)


def data_issue_action(
    permission: DataIssuePermission,
    label: str,
    *,
    condition: str | None = None,
    context: str | None = None,
) -> PermissionReferenceAction:
    # Pull grants from the policy used by issue queries and mutations.
    return action(
        permission.value,
        label,
        DATA_ISSUE_PERMISSION_ROLES[permission],
        conditions=data_issue_conditions(condition) if condition else None,
        context=context,
    )


def use_case_editor_action(
    name: str, label: str, *, context: str | None = None
) -> PermissionReferenceAction:
    # Functional ownership can grant authority without a separate Data Domain responsibility row.
    return action(
        name,
        label,
        CATALOGUE,
        conditions=dict.fromkeys(
            ("guest", "central_data_steward"), "Domain functional owner"
        ),
        context=context,
    )


PERMISSION_REFERENCE = PermissionReference(
    roles=[
        *(
            PermissionReferenceRole(id=role, label=label, scope="platform")
            for role, label in PLATFORM_ROLE_LABELS.items()
        ),
        *(
            PermissionReferenceRole(id=role, label=label, scope="data_domain")
            for role, label in ROLE_LABELS.items()
        ),
        *(
            PermissionReferenceRole(id=role, label=label, scope="application")
            for role, label in APPLICATION_ROLE_LABELS.items()
        ),
        PermissionReferenceRole(
            id="application_owner", label=APPLICATION_OWNER_LABEL, scope="application"
        ),
    ],
    experiences=[
        experience(
            "Business Terms",
            action(
                "can_read_business_term",
                "Read terms",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="The glossary owner can also read a private glossary. Imported terms require access to their source glossary.",
            ),
            action("can_create_business_term", "Create terms", CATALOGUE),
            action("can_manage_business_term", "Edit working drafts", CATALOGUE),
            action(
                "can_manage_business_term_relationships",
                "Manage relationships",
                CATALOGUE,
            ),
            action("can_publish_business_term", "Publish terms", PUBLICATION),
            action("can_archive_business_term", "Archive terms", PUBLICATION),
            action("can_restore_business_term", "Restore terms", PUBLICATION),
            action(
                "can_discard_business_term_draft", "Discard eligible drafts", CATALOGUE
            ),
            action(
                "can_read_business_term_revisions",
                "Read or compare Term revisions",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="Revision history follows Term visibility. Working drafts can have additional editing requirements.",
            ),
            action(
                "can_suggest_business_term_drafts",
                "Suggest draft Terms from source text",
                CATALOGUE,
                context="Glossary management and AI Generation contribution settings apply before returning suggestions.",
            ),
            action(
                "can_create_business_term_drafts_from_suggestions",
                "Create drafts from selected suggestions",
                CATALOGUE,
                context="Glossary management and Term creation contribution settings apply when the selected drafts are committed.",
            ),
            action("can_transfer_business_term_ownership", "Transfer ownership"),
        ),
        experience(
            "Glossaries and Collections",
            action(
                "can_read_glossary",
                "Read glossaries and collections",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context=GLOSSARY_CONTEXT,
            ),
            action(
                "can_manage_glossary",
                "Edit Glossaries and Collections",
                CATALOGUE,
            ),
            action(
                "can_delete_glossary",
                "Delete eligible glossaries and collections",
                CATALOGUE,
            ),
            action(
                "can_manage_glossary_relationships",
                "Manage glossary relationships",
                CATALOGUE,
            ),
            action(
                "can_manage_glossary_relationship_types",
                "Create, edit, retire or restore relationship types",
                CATALOGUE,
                context="Type definitions and starter types follow exact Glossary governance. Relationship contribution rules apply.",
            ),
            action(
                "can_export_glossary_excel",
                "Download Excel data or an import template",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="Requires a readable Glossary. The workbook filters editable revision data by management authority.",
            ),
            action(
                "can_import_glossary_excel",
                "Stage, review and commit Excel imports",
                CATALOGUE,
                context="Requires Glossary management. Only the uploader can access a staged import, and contribution settings apply when committing.",
            ),
            action(
                "can_validate_glossary_taxonomy",
                "Validate a Turtle taxonomy preview",
                CATALOGUE,
                context="Requires Glossary management. Validation also checks authority for affected existing subject terms.",
            ),
            action(
                "can_import_glossary_taxonomy",
                "Apply a validated Turtle taxonomy",
                CATALOGUE,
                context="Requires Glossary management, a current authorized preview and contribution availability. Existing subject terms also require management authority.",
            ),
            action(
                "can_create_glossary",
                "Create a Glossary or Collection",
                CATALOGUE,
                context="Creation follows the destination Data Domain’s governance and contribution settings.",
            ),
            action("can_transfer_glossary_ownership", "Transfer ownership"),
        ),
        experience(
            "Business Objects and Attributes",
            action(
                "can_read_business_concept",
                "Read objects and attributes",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context=GLOSSARY_CONTEXT,
            ),
            action(
                "can_manage_business_concept",
                "Create and edit objects and attributes",
                CATALOGUE,
            ),
            action(
                "can_manage_business_concept_relationships",
                "Manage relationships",
                CATALOGUE,
            ),
            action(
                "can_publish_business_concept", "Publish working drafts", PUBLICATION
            ),
            action(
                "can_archive_business_concept",
                "Archive objects and attributes",
                PUBLICATION,
            ),
            action(
                "can_restore_business_concept",
                "Restore objects and attributes",
                PUBLICATION,
            ),
        ),
        experience(
            "Business Concept References",
            action(
                "can_import_business_concept_references",
                "Import Business Objects and Attributes as virtual references",
                CATALOGUE,
                context="The source must be readable and the destination Collection manageable. The destination contribution settings apply.",
            ),
            action(
                "can_edit_business_concept_reference_definition",
                "Edit a virtual reference’s local definition",
                CATALOGUE,
                context="Authority follows the destination Collection. The source definition and publication history remain authoritative.",
            ),
            action(
                "can_remove_business_concept_reference",
                "Remove a virtual reference from a Collection",
                CATALOGUE,
                context="Destination governance and contribution settings apply. Existing dependencies can prevent removal.",
            ),
        ),
        experience(
            "Discussions",
            action(
                "can_read_catalogue_discussions",
                "Read discussions on catalogue records",
                SIGNED_IN,
                context="Access follows each supported record. Private Glossaries and Data Issues retain their visibility and participation limits.",
            ),
            action(
                "can_add_business_term_comment",
                "Comment on Terms, Objects and Attributes",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="Comments follow visibility of the Term or concept and the applicable contribution settings.",
            ),
            action(
                "can_add_critical_data_element_comment",
                "Comment on Critical Data Elements",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="The designation follows its referenced Term’s visibility. Contribution settings apply.",
            ),
            action(
                "can_edit_own_catalogue_comment",
                "Edit a comment you authored",
                (),
                conditions=dict.fromkeys(SIGNED_IN, "Comment author"),
                context="The target must still be readable. Changes are versioned.",
            ),
            action(
                "can_moderate_business_term_comments",
                "Moderate Term and Business concept discussions",
                CATALOGUE,
                context="Term governance applies to active and archived concepts.",
            ),
            action(
                "can_moderate_critical_data_element_comments",
                "Moderate Critical Data Element discussions",
                CATALOGUE,
                context="Enterprise designation moderation requires an administrator. Scoped designations follow their Data Domain’s governance, including after retirement.",
            ),
            scope_note="Discussion access follows the underlying record and the commenter’s relationship to it.",
        ),
        experience(
            "Data Domains",
            action(
                "can_read_data_domain",
                "Browse Data Domains and subdomains",
                SIGNED_IN,
                context="Public catalogue mode exposes discoverable Data Domain information without sign-in.",
            ),
            action(
                "can_read_data_domain_stewards",
                "View the Domain Owner and Steward roster",
                SIGNED_IN,
                context="The roster is readable through catalogue discovery. Reading the roster does not allow assignment changes.",
            ),
            action(
                "can_manage_domain_stewards",
                "Find users and add or remove Stewards",
                DATA_DOMAIN_ROSTER,
                context="Administrators, the canonical functional owner, and exact-domain Lead Data Stewards can manage Steward and Lead Data Steward assignments. Account administration and the functional-owner assignment are separate.",
            ),
            action(
                "can_create_domain",
                "Create a root Data Domain",
                context="An administrator selects the initial functional owner.",
            ),
            action(
                "can_create_subdomain",
                "Create a direct subdomain",
                DATA_DOMAIN_OWNERSHIP,
                context="Administrators or the parent’s canonical functional owner can create a direct child and choose its initial owner. The three-level limit applies.",
            ),
            action(
                "can_manage_domain_record",
                "Edit domain details or delete a domain branch",
                DATA_DOMAIN_OWNERSHIP,
                context="Administrators or the canonical owner of the record or its immediate parent can act. Deleting the selected record also removes its descendants and their governed contents, subject to dependency checks.",
            ),
            action(
                "can_reparent_data_domain",
                "Move a domain to another parent",
                DATA_DOMAIN_OWNERSHIP,
                context="Requires administrator authority or ownership of the domain being moved. Parent ownership alone is insufficient. Moves obey the depth and cycle rules.",
            ),
            action(
                "can_transfer_data_domain_ownership",
                "Transfer functional ownership",
                context="Changing an existing domain’s functional owner is administrator-only and updates the linked Data Domain Owner responsibility.",
            ),
            action(
                "can_read_shared_data_domain_activity",
                "View shared domain change history",
                CATALOGUE,
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward"), "Own activity only"
                ),
                context="The exact-domain governance team and the canonical functional owner can see shared activity, subject to record visibility. Other signed-in users see only their own receipts.",
            ),
            action(
                "can_read_data_domain_maturity",
                "View domain maturity indicators",
                SIGNED_IN,
                context="Domain indicators and their records follow catalogue visibility. Enterprise Data Management Maturity uses a separate permission.",
            ),
            action(
                "can_read_data_domain_admin_inventory",
                "Open the administrative domain inventory and statistics",
                context="Administrators can inspect full domain statistics, including draft and private records.",
            ),
            action(
                "can_manage_data_domain_feature_scopes",
                "Manage domain contribution settings",
                context="Administrators can enable or disable contribution groups for specific Data Domains. Contribution settings do not grant editing rights.",
            ),
            scope_note="Roster management applies to the exact Data Domain. Functional owners can maintain direct subdomain records without acquiring their roster or catalogue authority.",
        ),
        experience(
            "Data Products",
            action(
                "can_read_data_product",
                "Browse products and releases",
                SIGNED_IN,
                context="Signed-in users can read catalogue products and release records. Anonymous catalogue browsing, where enabled, exposes published products.",
            ),
            action("can_favorite_data_product", "Save personal favourites", SIGNED_IN),
            action(
                "can_create_data_product",
                "Create catalogue products",
                CATALOGUE,
                context="The destination Data Domain governs creation. Non-administrators can nominate only themselves as the first owner.",
            ),
            action(
                "can_manage_data_product",
                "Edit products and move eligible drafts",
                CATALOGUE,
                context="A move requires authority in both the current and destination Data Domains. Declaration-managed edits to a published major require publication authority. Its Data Domain and architecture are fixed.",
            ),
            action(
                "can_transition_data_product_status",
                "Contain or retire products",
                CATALOGUE,
                context="Current status and publication history constrain transitions. A published product cannot return to a pre-publication stage.",
            ),
            action(
                "can_suggest_data_product_definition",
                "Suggest a product definition",
                CATALOGUE,
                context="Requires authority in the selected Data Domain and, when editing, on the saved product. Requires a configured Generation provider.",
            ),
            action(
                "can_manage_data_product_assets",
                "Manage linked Assets",
                CATALOGUE,
                context="Membership is subject to the Asset's eligibility, exact Data Domain and retained Product family claims. Published changes use the release workflow.",
            ),
            action(
                "can_link_data_product_use_cases", "Link or unlink Use Cases", CATALOGUE
            ),
            action(
                "can_link_data_product_business_terms",
                "Manage Business Term links",
                CATALOGUE,
                context="Authority is checked on the Business Term's Glossary. Adding or restoring a link requires the same Data Domain as the Product. Changes use the Term's working revision and respect both contribution settings.",
            ),
            action(
                "can_validate_data_product_publication",
                "Validate a publication plan",
                PUBLICATION,
                context="Validation checks the proposed declaration and dependencies without creating a release.",
            ),
            action(
                "can_publish_data_product",
                "Publish a release",
                PUBLICATION,
                context="Publication requires eligible Asset membership, an acknowledged Owner, a valid declaration and current publication state. Applies to a direct publish and to saves that create a release.",
            ),
            action(
                "can_create_data_product_publication_draft",
                "Stage a declaration-based draft",
                PUBLICATION,
                context="A staged draft does not publish a release. Non-administrators can nominate only themselves.",
            ),
            action(
                "can_propose_data_product_successor",
                "Propose a new major version",
                PUBLICATION,
                context="The predecessor must have a release and no immediate successor. The new major needs its own ownership acknowledgement.",
            ),
            action("can_certify_data_product", "Set or clear certification"),
            action(
                "can_delete_data_product",
                "Delete unpublished products",
                context="Products with publication history must be retired; dependent records can also prevent deletion.",
            ),
            action(
                "can_transfer_data_product_ownership",
                "Assign another owner or propose a transfer",
                context="On an active published Product, the current Owner stays in place until the nominee accepts and a release completes the transfer.",
            ),
            action(
                "can_acknowledge_data_product_ownership",
                "Acknowledge ownership",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Named owner"
                ),
                context="Only the named current or pending Owner can acknowledge their own assignment in My tasks.",
            ),
            action("can_read_data_product_review", "Read product reviews", SIGNED_IN),
            action(
                "can_retry_data_product_review",
                "Retry a failed product review",
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward", *GOVERNANCE_ROLES),
                    "Owner or submitter",
                ),
                context="The current Product Owner and the human submitter of that revision can retry. A machine submission gives no retry authority to the credential issuer.",
            ),
            action(
                "can_add_data_product_comment",
                "Read or post in the discussion",
                SIGNED_IN,
            ),
            action(
                "can_edit_data_product_comment",
                "Edit own comments",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Comment author"
                ),
            ),
            action(
                "can_moderate_data_product_comments", "Moderate comments", CATALOGUE
            ),
        ),
        experience(
            "Use Cases",
            action(
                "can_read_use_case",
                "Browse Use Cases, Activities and benefits",
                SIGNED_IN,
                context="Public catalogue mode exposes these records without sign-in. Linked Business Terms still follow their Glossary's visibility.",
            ),
            action(
                "can_read_use_case_contract_data_products",
                "View Data Products used through contracts",
                SIGNED_IN,
                context="This signed-in projection shows product usage and contract counts. Editing and approval use the Data Use Contract workflow.",
            ),
            use_case_editor_action(
                "can_create_use_case",
                "Create Use Cases",
                context="Creation is scoped to the destination Data Domain. Non-administrators can assign only themselves as the first Use Case Owner.",
            ),
            use_case_editor_action(
                "can_manage_use_case",
                "Edit Use Cases and change status",
                context="Authority follows the Use Case's Data Domain. Being named as the Use Case Owner grants no independent edit right.",
            ),
            use_case_editor_action(
                "can_move_use_case",
                "Move Use Cases between domains",
                context="The editor needs authority in both the current and destination Data Domains, and both contribution scopes must permit the change.",
            ),
            action("can_transfer_use_case_ownership", "Transfer Use Case ownership"),
            use_case_editor_action(
                "can_assess_use_case_strategy",
                "Update the strategic assessment",
                context="Changes require a human editor. High or Critical strategic importance requires a justification.",
            ),
            use_case_editor_action(
                "can_generate_use_case_context_draft",
                "Generate a Use Case draft from context",
                context="Requires permission to create a Use Case in at least one enabled Data Domain and a configured Generation provider. Saving uses the chosen destination's rules.",
            ),
            use_case_editor_action(
                "can_link_use_case_business_terms",
                "Manage Business Term links",
                context="Editors can select terms that are readable and active, including terms in other Data Domains. Links do not change the term definition.",
            ),
            action(
                "can_manage_use_case_supporting_products",
                "Link or unlink supporting Data Products",
                CATALOGUE,
                context="Governed by the Data Product's exact Data Domain. Use Case edit rights alone do not authorize a Product link.",
            ),
            use_case_editor_action(
                "can_manage_use_case_activities",
                "Create, edit or remove Activities",
                context="Activities inherit editing authority from the parent Use Case. Activities used by a Data Use Contract cannot be deleted.",
            ),
            use_case_editor_action(
                "can_assign_use_case_activity_owner",
                "Set an Activity Owner",
                context="An editor may set an enabled owner override. Without an override, the Activity inherits the current Use Case Owner.",
            ),
            use_case_editor_action(
                "can_manage_use_case_business_values",
                "Create, edit or remove Business Value benefits",
                context="Benefits use the parent Use Case's edit authority and their own contribution checks.",
            ),
            use_case_editor_action(
                "can_suggest_use_case_business_values",
                "Suggest Business Value benefits",
                context="Suggestions require parent editing rights, contribution availability and the configured AI provider. A suggestion must be explicitly saved.",
            ),
            action(
                "can_request_use_case_activity_data_access",
                "Request data access for an Activity",
                SIGNED_IN,
                context="Any enabled user can submit for an eligible Activity. Product approval is governed by the Data Use Contract workflow.",
            ),
            use_case_editor_action("can_assign_use_case_tags", "Assign or remove Tags"),
            action(
                "can_add_use_case_comment",
                "Read or post in the discussion",
                SIGNED_IN,
            ),
            action(
                "can_edit_use_case_comment",
                "Edit own comments",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Comment author"
                ),
            ),
            use_case_editor_action(
                "can_moderate_use_case_comments", "Moderate comments"
            ),
        ),
        experience(
            "Data Use Contracts",
            action(
                "can_read_data_use_contract",
                "Browse saved contracts and decisions",
                SIGNED_IN,
                context="Any enabled signed-in user can read saved contracts, including the recorded Product decisions.",
            ),
            action(
                "can_read_data_use_contract_revisions",
                "Browse, compare or export ODCS revisions",
                SIGNED_IN,
                context="Revision and YAML reads follow contract visibility. They show saved evidence, approved terms or implemented access without provisioning access.",
            ),
            action(
                "can_read_data_use_contract_deployed_views",
                "Inspect deployed views",
                SIGNED_IN,
                context="Marketplace checks contract visibility before verifying deployed view metadata. This does not grant source data access.",
            ),
            action(
                "can_preview_data_use_contract_scope",
                "Preview request scope and risk",
                SIGNED_IN,
                context="Preview validates requested tables, columns and policies. It does not submit a contract.",
            ),
            action(
                "can_submit_data_use_contract",
                "Submit access requests",
                SIGNED_IN,
                context="Any enabled signed-in user can request access for an eligible Use Case Activity and Product selection.",
            ),
            action(
                "can_confirm_data_use_contract_request_review",
                "Read, edit or confirm a saved request review",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Review requester"
                ),
                context="Only the original requester can read, edit an unsubmitted draft or confirm its current request key. Edits rotate the confirmation key; submitted reviews retain their saved evidence.",
            ),
            action(
                "can_update_data_use_contract",
                "Edit an eligible legacy request",
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward", *GOVERNANCE_ROLES), "Requester"
                ),
                context="Legacy fields can change only before any decision or implementation and before an ODCS revision exists.",
            ),
            action(
                "can_capture_data_use_contract_initial_scope",
                "Validate or capture the initial ODCS scope",
                (),
                conditions=dict.fromkeys((*SIGNED_IN, *GOVERNANCE_ROLES), "Requester"),
                context="Only the requester can capture the initial scope while the contract is proposed and all approvals are pending.",
            ),
            action(
                "can_edit_data_use_contract_scope",
                "Validate, draft or commit Product scope changes",
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward", *GOVERNANCE_ROLES),
                    "Assigned approval owner",
                ),
                context="Addenda stay within the original request and the assigned Product scope. Shared terms are protected. A pending draft must be committed by its author.",
            ),
            action(
                "can_read_data_use_contract_approval_scope",
                "Inspect assigned approval scope",
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward", *GOVERNANCE_ROLES),
                    "Assigned approval owner",
                ),
                context="The assignment and current revision determine the Product scope fingerprint shown before a decision.",
            ),
            action(
                "can_decide_data_use_contract_approval",
                "Approve or reject an assigned Product",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Assigned approval owner"
                ),
                context="The owner is copied at submission. Only that person can make an ordinary pending decision. Rejection requires a reason. Implementation blocks further decisions.",
            ),
            action(
                "can_override_data_use_contract_approval",
                "Override a pending approval",
                context="Administrators can explicitly approve a pending assignment with a reason before implementation. This authority does not include rejection.",
            ),
            action(
                "can_submit_data_use_contract_amendment",
                "Amend effective contract terms",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Original requester"
                ),
                context="An effective approved contract and no open review are required. Changed Product obligations return for approval while effective and implemented evidence is retained.",
            ),
            action(
                "can_read_data_use_contract_my_reviews",
                "View personal approval tasks and history",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Own assignments"
                ),
                context="The queue follows the approval owner copied at submission. Completed tasks also require a decision made by that user.",
            ),
            action(
                "can_retry_data_use_contract_deployment",
                "Retry an outstanding deployment",
                context="Only an eligible blocked or retry-scheduled deployment may be requeued. The worker applies the effective approved revision.",
            ),
            action(
                "can_delete_data_use_contract",
                "Delete a contract and its evidence",
                context="Dependent records or an active deployment can block deletion. Deletion does not revoke external source access.",
            ),
        ),
        experience(
            "Data Issues",
            action(
                "can_read_data_issue",
                "Read, search or export issues and history",
                DATA_ISSUE_PARTICIPATION_ROLES,
                conditions=data_issue_conditions("Issue participant"),
                context="Reporters, accountable owners and named action assignees can read their issues. Private subject access still applies to the whole issue.",
            ),
            action(
                "can_report_data_issue",
                "Report issues",
                SIGNED_IN,
                context="Any enabled user can report to an eligible Data Domain. Subject visibility, intake routing and contribution settings apply.",
            ),
            data_issue_action(
                DataIssuePermission.EDIT,
                "Edit issue details",
                condition="Reporter during intake",
                context="Reporters can edit in New and Triage. Closed issues must be reopened before editing.",
            ),
            data_issue_action(
                DataIssuePermission.SUBJECTS,
                "Add, edit or remove subjects",
                condition="Reporter during intake",
                context="Reporters can manage subjects in New and Triage. Subject visibility and the primary-subject rules still apply.",
            ),
            data_issue_action(
                DataIssuePermission.TRIAGE,
                "Start or complete triage",
                context="Triage moves a New issue to Triage.",
            ),
            data_issue_action(
                DataIssuePermission.ASSIGN,
                "Assign issue accountability",
                context="Accountability can be assigned while the issue is open.",
            ),
            data_issue_action(
                DataIssuePermission.MANAGE,
                "Manage remediation and issue workflow",
                condition="Accountable owner",
                context="Includes planning, action suggestions, managing actions and evidence, linking external records, blocking and unblocking, submitting for verification, alternative closure and reopening. Each operation has its own lifecycle rules.",
            ),
            action(
                "can_update_data_issue_action_progress",
                "Update remediation action progress",
                DATA_ISSUE_PERMISSION_ROLES[DataIssuePermission.MANAGE],
                conditions=data_issue_conditions("Owner or assigned to action"),
                context="Accountable owners and domain governance can manage actions. A named assignee can update only their own action status, completion summary or cancellation reason while the issue is open.",
            ),
            data_issue_action(
                DataIssuePermission.VERIFY,
                "Verify remediation or return for rework",
                context="Applies in Verification. Passing closes the issue as remediated. Failing returns it to In progress.",
            ),
            data_issue_action(
                DataIssuePermission.RISK,
                "Accept risk",
                context="Available from Triage through Verification and requires a future review date.",
            ),
            action(
                "can_add_data_issue_comment",
                "Read or post in the discussion",
                DATA_ISSUE_PARTICIPATION_ROLES,
                conditions=data_issue_conditions("Issue participant"),
                context="Discussion access follows the issue's visibility, including protected subjects.",
            ),
            action(
                "can_edit_data_issue_comment",
                "Edit own comments",
                (),
                conditions=dict.fromkeys(
                    (*SIGNED_IN, *GOVERNANCE_ROLES), "Comment author"
                ),
                context="Only the author can edit an existing comment they can access.",
            ),
            action(
                "can_moderate_data_issue_comments",
                "Moderate comments",
                DATA_ISSUE_PERMISSION_ROLES[DataIssuePermission.MANAGE],
                conditions=data_issue_conditions("Accountable owner"),
                context="Moderation removes content while retaining replies. Data Issue contribution settings apply.",
            ),
        ),
        experience(
            "Business Rules",
            action(
                "can_read_business_rule",
                "Browse Rules and version history",
                SIGNED_IN,
                context="Enabled signed-in users can read Rules in every Data Domain, including drafts and historical versions. New links to logical targets still require browseable targets.",
            ),
            action(
                "can_create_business_rule",
                "Create a Business Rule",
                CATALOGUE,
                context="Creation requires authority in the selected governing Data Domain and an unused Rule key.",
            ),
            action(
                "can_manage_business_rule",
                "Save a new Rule version",
                CATALOGUE,
                context="Changes start from the latest version and must be material. Older snapshots are retained.",
            ),
            action(
                "can_publish_business_rule",
                "Set a Rule to Published",
                CATALOGUE,
                context="Publishing uses ordinary exact-domain Rule management authority. It is a status on an immutable version.",
            ),
            action(
                "can_retire_business_rule",
                "Retire a Rule",
                CATALOGUE,
                context="Retirement creates a new version and preserves published history.",
            ),
            action(
                "can_move_business_rule",
                "Change a Rule’s governing Data Domain",
                CATALOGUE,
                context="The editor needs authority in both the current and destination Data Domains. Contribution settings apply to both, and earlier versions retain their original governing domain.",
            ),
            action(
                "can_assign_business_rule_accountability",
                "Assign a Rule Owner or Steward",
                CATALOGUE,
                context="New assignees must be enabled users. These Rule-level assignments record accountability and give no independent editing authority.",
            ),
            action(
                "can_manage_business_rule_relationships",
                "Manage Logical Entity and Attribute applicability",
                CATALOGUE,
                context="Supplied logical targets must be browseable. Link changes are recorded on a new Rule version.",
            ),
            action(
                "can_manage_business_rule_check_evidence",
                "Link, replace or unlink Data Quality Check evidence",
                CATALOGUE,
                context="Requires authority on every affected Rule’s latest version. Check ownership or Asset custody alone does not grant this action.",
            ),
            action(
                "can_delete_business_rule_draft",
                "Delete a never-published draft Rule",
                CATALOGUE,
                context="Requires the latest draft and authority in every historical Data Domain. Deletion removes the Rule history and its links while keeping the linked Logical concepts, Checks and audit receipts.",
            ),
            action(
                "can_configure_business_rule_soda_evidence_mapping",
                "Configure Soda standard-code evidence mapping",
                context="Source System administrators configure exact standard codes. An eligible import can add Check evidence to a non-retired Rule through a successor version.",
            ),
            scope_note="Business Rule writes follow the Rule’s exact Data Domain. Existing versions remain immutable.",
        ),
        experience(
            "Critical Data Elements",
            action(
                "can_read_critical_data_element",
                "Read designations and related Assets",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="The designation follows its referenced Term’s Glossary visibility. Public discovery has separate eligibility rules.",
            ),
            action(
                "can_create_critical_data_element",
                "Propose a designation",
                CATALOGUE,
                context="The referenced Term must be readable and active. Enterprise proposals require an administrator.",
            ),
            action(
                "can_manage_critical_data_element",
                "Edit designations",
                CATALOGUE,
                context="Enterprise designations require an administrator.",
            ),
            action(
                "can_approve_critical_data_element",
                "Approve proposed designations",
                PUBLICATION,
                context="The designation must be proposed and its Business Term must be current and active. Enterprise designations require an administrator.",
            ),
            action(
                "can_retire_critical_data_element",
                "Retire designations",
                PUBLICATION,
                context="Enterprise designations require an administrator.",
            ),
            action(
                "can_reactivate_critical_data_element",
                "Reactivate designations",
                CATALOGUE,
                context="Enterprise designations require an administrator.",
            ),
        ),
        experience(
            "Logical Data Models",
            action(
                "can_read_logical_data_model",
                "Browse models, concepts and diagrams",
                SIGNED_IN,
                context="Catalogue browsing, diagrams and Explorer show published models, Entities and Attributes.",
            ),
            action(
                "can_export_logical_data_model",
                "Download published models as DBML",
                SIGNED_IN,
                context="Model-only and one-hop exports follow the same publication limits as the diagram.",
            ),
            action(
                "can_create_logical_data_model",
                "Create and publish models from DBML",
                LOGICAL_MODEL_MANAGEMENT,
                context="Choose at least one Data Domain or Application Domain. The importer must have authority over each selected domain and confirm a signed review.",
            ),
            action(
                "can_manage_logical_data_model",
                "Update and publish models from DBML",
                LOGICAL_MODEL_MANAGEMENT,
                context="Either assigned team can update contents by Merge, Synchronize or Replace. Removals require confirmation and retained references can block them.",
            ),
            action(
                "can_manage_logical_data_model_relationships",
                "Maintain Entity relationships in DBML imports",
                LOGICAL_MODEL_MANAGEMENT,
                context="Relationship and Attribute endpoint changes are reviewed and published with the imported model contents.",
            ),
            action(
                "can_change_logical_data_model_scope",
                "Change a model’s domain assignments",
                LOGICAL_MODEL_MANAGEMENT,
                context="Import requires authority over the current and replacement domain for every changed link. At least one assignment must remain.",
            ),
            action(
                "can_manage_logical_data_model_mappings",
                "Maintain Business and Asset mappings from logical concepts",
                LOGICAL_MODEL_MANAGEMENT,
                context="Select eligible Business Objects or Attributes and Table or Column Assets from the published concept’s link editor. Contribution rules apply.",
            ),
            action(
                "can_manage_logical_data_model_mapping_analysis",
                "Run and review physical mapping analysis",
                LOGICAL_MODEL_MANAGEMENT,
                context="Model editors can review and clear analyses. Accepting a suggestion writes a mapping after checking current scope and contribution rules.",
            ),
            action(
                "can_delete_logical_data_model",
                "Permanently delete models",
                LOGICAL_MODEL_MANAGEMENT,
                context="Deletion requires authority over every assigned domain. Only administrators can delete an unassigned model. Retained references can block removal.",
            ),
            scope_note="Maintenance follows exact Data Domain governance, exact Application Domain ownership or Data Custodian assignment. Model scope is independent of mapped Assets.",
        ),
        experience(
            "Lineage and Linkage",
            action(
                "can_read_business_term_asset_mappings",
                "View Business Term links to Data Assets",
                CATALOGUE,
                conditions=GLOSSARY_READ,
                context="Readers need access to the Term and its Glossary. The linked Assets view omits archived Assets. Public discovery applies its own visibility rules.",
            ),
            action(
                "can_read_business_layer_linkage",
                "View Business layer Linkage",
                CATALOGUE,
                conditions=dict.fromkeys(GLOSSARY_READ, "Public Collection"),
                context="The Collection owner can also read a private Collection. The three-lane view follows explicit links from a readable Object or Attribute through published logical concepts to physical Assets.",
            ),
            action(
                "can_read_data_explorer_linkage",
                "Explore links across layers",
                SIGNED_IN,
                context="Data Explorer follows visible, explicit links from supported starting records, including published logical concepts. Eligible public graphs are also available in public discovery mode.",
            ),
            action(
                "can_read_data_asset_lineage",
                "View technical Table and Column lineage",
                SIGNED_IN,
                context="Technical lineage follows recorded upstream and downstream Data Flow edges. Public discovery filters the graph by Asset visibility.",
            ),
            action(
                "can_publish_data_asset_custom_lineage",
                "Validate and publish manual or uploaded technical lineage",
                ASSET_METADATA,
                context="Every changed endpoint must be within the caller’s authorized Asset scope. Contribution and graph validation checks apply.",
            ),
            action(
                "can_assign_data_asset_lineage_source_scope",
                "Configure a Source System’s lineage import scope",
                context="This administrative setting is separate from permission to publish individual lineage edges.",
            ),
            action(
                "can_manage_collection_logical_mapping_analysis",
                "Run and review Collection-to-Logical mapping analysis",
                CATALOGUE,
                context="The workflow follows Collection governance. Accepting a suggestion rechecks the exact Business and logical mapping scopes.",
            ),
            action(
                "can_manage_glossary_asset_mapping_analysis",
                "Run and review Glossary-to-Asset mapping analysis",
                conditions={
                    **dict.fromkeys(GOVERNANCE_ROLES, "With Asset custody"),
                    **dict.fromkeys(ASSET_METADATA_ROLES, "With Glossary governance"),
                },
                context="Generation and acceptance require Glossary authority and Asset maintenance inside the eligible Data Domain. Acceptance uses the governed direct mapping workflow.",
            ),
            action(
                "can_manage_business_term_asset_mappings",
                "Add or remove direct Business Term–Asset links",
                conditions={
                    **dict.fromkeys(GOVERNANCE_ROLES, "With Asset custody"),
                    **dict.fromkeys(ASSET_METADATA_ROLES, "With Term governance"),
                },
                context="Writes require both authority over the Term and Asset maintenance authority. New links require a non-archived Business Term and an eligible Asset in the same effective Data Domain as its Glossary. Contribution rules apply.",
            ),
            action(
                "can_manage_business_concept_logical_mappings",
                "Link Business Objects and Attributes to logical concepts",
                CATALOGUE,
                context="The Business concept editor uses exact Collection Data Domain governance. Select a published Entity for an Object or a published Logical Attribute for an Attribute. This editor cannot replace a different Business concept’s link. Business and logical contribution scopes apply.",
            ),
            action(
                "can_manage_logical_to_business_mappings",
                "Link logical concepts to Business Objects and Attributes",
                LOGICAL_MODEL_MANAGEMENT,
                context="The logical editor uses model maintenance authority and only offers eligible, readable Business concepts. The model’s logical mapping contribution rules apply.",
            ),
            action(
                "can_manage_logical_to_asset_mappings",
                "Link logical concepts to Tables and Columns",
                LOGICAL_MODEL_MANAGEMENT,
                context="The logical editor uses model maintenance authority. Entities select Tables and Logical Attributes select Columns. The model’s logical mapping contribution rules apply.",
            ),
            action(
                "can_manage_data_asset_logical_mappings",
                "Link Tables and Columns to logical concepts",
                ASSET_METADATA,
                context="The Asset editor uses Source System custody and selects a published Entity or Logical Attribute. It cannot take over a logical concept with a different physical implementation. Existing and proposed contribution scopes apply.",
            ),
            scope_note="Semantic links describe meaning and implementation. Technical lineage follows recorded data flow.",
        ),
        experience(
            "Data Assets",
            action(
                "can_read_data_asset",
                "Browse Assets, relationships and lineage",
                SIGNED_IN,
                context="This reads catalogue metadata. In public catalogue mode, discoverable Assets and eligible exploration views may also be available without sign-in.",
            ),
            action(
                "can_manage_data_asset",
                "Create or edit Asset metadata",
                ASSET_METADATA,
                context="Creation uses the destination Source System; edits use the current one. Technical roles follow the Source System's Application Domain and descendants. Unassigned Sources and Assets without a Source are administrator-only.",
            ),
            action(
                "can_reassign_data_asset_source",
                "Change an eligible Asset's Source System",
                ASSET_METADATA,
                context="Both source scopes must be writable. Discovered source identity stays fixed; Manual Assets follow their own maintenance workflow.",
            ),
            action(
                "can_assign_data_asset_owner",
                "Assign or clear Data Owner metadata",
                ASSET_METADATA,
                context="An Asset's Data Owner is accountability metadata. Assignment does not confer Asset maintenance rights.",
            ),
            action(
                "can_manage_data_asset_attribute_values",
                "Maintain configured attribute values",
                ASSET_METADATA,
                context="Values must match the Asset's enabled attribute definitions. Changing definitions is a separate administrator action.",
            ),
            action(
                "can_archive_data_asset",
                "Archive Assets",
                ASSET_METADATA,
                context="Archiving keeps Asset identity. Manual Assets use their scoped maintenance workflow, including separate restore rules.",
            ),
            action(
                "can_manage_data_asset_relationships",
                "Maintain Asset relationships and custom lineage",
                ASSET_METADATA,
                context="Authority must cover each current and proposed endpoint through its canonical Source System. A relationship does not extend custody.",
            ),
            action(
                "can_assign_data_asset_tags",
                "Assign or remove Tags",
                (*CATALOGUE, *ASSET_METADATA_ROLES),
                context="Asset custody or governance in the Asset's effective Data Domain can grant Tag assignment.",
            ),
            action(
                "can_manage_data_asset_quality_checks",
                "Create, edit or retire Quality Checks",
                DATA_QUALITY_CHECK_MANAGEMENT,
                context="Asset custody or governance in the effective Data Domain can grant ordinary Data Quality maintenance. Connector-specific administration has separate rules.",
            ),
            action(
                "can_move_data_asset_data_domain",
                "Approve an Asset Data Domain handover",
                context="An administrator reviews the Table and contained Columns together. Retained Product claims and Business Term mappings can block the move.",
            ),
            action(
                "can_manage_asset_metadata_definitions",
                "Manage technical metadata definitions",
                context="Asset types, relationship types and attribute definitions are administrator-managed.",
            ),
            action(
                "can_add_data_asset_comment",
                "Read or post in the discussion",
                SIGNED_IN,
            ),
            action(
                "can_edit_data_asset_comment",
                "Edit own comments",
                (),
                conditions=dict.fromkeys(
                    (
                        *SIGNED_IN,
                        *GOVERNANCE_ROLES,
                        *APPLICATION_ROLE_LABELS,
                        "application_owner",
                    ),
                    "Comment author",
                ),
            ),
            action(
                "can_moderate_data_asset_comments",
                "Moderate comments",
                (*CATALOGUE, *ASSET_METADATA_ROLES),
                context="Moderation reuses the Asset Tag assignment authority.",
            ),
            scope_note="Asset custody follows the Source System’s Application Domain and descendants. Application ownership alone gives no Asset maintenance rights.",
        ),
        PermissionReferenceExperience(
            label="Manual Assets",
            scope_note="Personal maintenance follows Source System custody. Automations require an explicit grant for the Manual Source System.",
            actions=[
                action(
                    "can_read_manual_assets",
                    "Browse Manual Asset records",
                    SIGNED_IN,
                    context="Personal catalogue reads use the Manual Source’s supported Asset types.",
                ),
                action(
                    "can_manage_manual_assets",
                    "Create or edit Manual Assets",
                    ASSET_METADATA,
                    context="The Manual Source must be active. Contribution rules apply to the Asset and affected hierarchy.",
                ),
                action(
                    "can_relocate_manual_asset",
                    "Rename or relocate Manual Assets",
                    ASSET_METADATA,
                    context="Relocation preserves identity and rechecks the affected parent and children.",
                ),
                action(
                    "can_change_manual_asset_lifecycle",
                    "Archive or restore Manual Assets",
                    ASSET_METADATA,
                    context="Existing name and governance references are preserved. Restore checks the current hierarchy.",
                ),
                action(
                    "can_import_manual_assets_workbook",
                    "Download a template, review and import a Manual Asset workbook",
                    ASSET_METADATA,
                    context="Workbook access requires maintenance authority on the active Manual Source. Import commits the reviewed workbook atomically.",
                ),
                action(
                    "can_manage_manual_asset_application_grants",
                    "Grant or revoke application maintenance for a Manual Source",
                    context="The application and Source System must share a Data Domain to enable the grant.",
                ),
            ],
            application_actions=[
                PermissionReferenceApplicationAction(
                    name="can_maintain_manual_assets_as_application",
                    label="Read and maintain Assets on an explicitly granted Manual Source",
                    required_grants=[
                        "manual_asset_maintenance:{source_id}",
                    ],
                    context="An enabled application credential requires this Source-specific grant. Product publication grants are not prerequisites. The application and Manual Source must share the exact Data Domain.",
                ),
            ],
        ),
        PermissionReferenceExperience(
            label="Data Quality",
            scope_note="Quality reads follow catalogue access. Check maintenance follows Asset custody or governance in the Asset’s effective Data Domain.",
            actions=[
                action(
                    "can_read_data_quality_overview",
                    "Browse quality scores, assessments and trends",
                    SIGNED_IN,
                    context="Includes Data Asset history and derived Data Product and Data Domain assessments. Public catalogue mode applies visibility to exposed records.",
                ),
                action(
                    "can_read_data_quality_evidence",
                    "Read Checks, executions and Results",
                    SIGNED_IN,
                    context="Catalogue evidence can be viewed without a contributor role. Raw Soda evidence requires an administrator session.",
                ),
                action(
                    "can_create_data_quality_check",
                    "Create Quality Checks",
                    DATA_QUALITY_CHECK_MANAGEMENT,
                    context="Check creation is scoped to the target Asset and its applicable contribution settings.",
                ),
                action(
                    "can_manage_data_quality_check",
                    "Edit Quality Checks",
                    DATA_QUALITY_CHECK_MANAGEMENT,
                    context="Data Custodians and Data Engineers use authorized Source System custody. Data Domain governance follows the Asset’s effective Data Domain.",
                ),
                action(
                    "can_delete_data_quality_check",
                    "Delete or deprecate Quality Checks",
                    DATA_QUALITY_CHECK_MANAGEMENT,
                    context="Checks with Results are deprecated to preserve evidence. Checks without Results can be deleted.",
                ),
                action(
                    "can_ingest_data_quality_execution",
                    "Ingest executions and Results",
                    context=f"Human ingestion requires an administrator. A separately authorized external agent can use the {DATA_QUALITY_INGEST_PERMISSION} grant within its exact Data Domain. External applications publish through their token API.",
                ),
                action(
                    "can_update_data_quality_execution",
                    "Update execution status and metadata",
                    context="The personal-session API requires an administrator and checks contribution scope for every affected Asset.",
                ),
                action(
                    "can_read_soda_data_quality_evidence",
                    "Inspect live Soda evidence",
                    context="Provider datasets, contracts and scans are available through an administrator session.",
                ),
                action(
                    "can_manage_soda_data_quality_mappings",
                    "Manage Soda catalog mappings",
                    context="Includes reading, testing, saving and breaking mappings to eligible catalog Assets.",
                ),
                action(
                    "can_run_soda_data_quality_scan",
                    "Preview, run or schedule Soda quality scans",
                    context="The scan uses saved, eligible datasource and catalog mappings. It collects Checks and latest evaluations for existing Assets.",
                ),
                action(
                    "can_reconcile_soda_data_quality_checks",
                    "Review and retire missing Soda Checks",
                    context="A snapshot can preview differences. Retirement requires fresh, complete live inventory and confirmation. Historical evidence is preserved.",
                ),
            ],
            application_actions=[
                PermissionReferenceApplicationAction(
                    name="can_read_application_data_quality_mappings",
                    label="Read eligible Soda mappings",
                    required_grants=["data_quality_mapping_read"],
                    context="The application sees mappings eligible in its registered Data Domain.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_submit_application_data_quality_scan",
                    label="Queue a mapped Soda quality scan",
                    required_grants=["data_quality_scan_submit"],
                    context="The catalog must resolve to one eligible saved Soda datasource mapping.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_read_application_data_quality_scan",
                    label="Read quality scan job status",
                    required_grants=["data_quality_scan_job_read"],
                    context="The job must belong to this application and its current Data Domain. Its mapping must still be authorized.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_read_application_data_quality_checks",
                    label="Read Quality Checks",
                    required_grants=["data_quality_check_read"],
                    context="Read Checks within the application’s effective Data Domain scope.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_create_application_data_quality_checks",
                    label="Create application-owned Checks",
                    required_grants=["data_quality_check_create"],
                    context="The server records application ownership. The target Asset must be eligible in the application’s Data Domain.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_read_application_data_quality_results",
                    label="Read Check results",
                    required_grants=["data_quality_result_read"],
                    context="Results are available for Checks within the application’s effective Data Domain scope.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_publish_application_data_quality_results",
                    label="Publish immutable Check results",
                    required_grants=["data_quality_result_publish"],
                    context="An application can publish evidence only to its own eligible Checks. Retry identities preserve existing observations.",
                ),
            ],
        ),
        experience(
            "Source Systems",
            action(
                "can_read_source_system_catalogue",
                "Browse Source Systems and catalogue metadata",
                SIGNED_IN,
                context="Public catalogue mode shows eligible Source System identities. Protected connection settings and scan operations use separate checks.",
            ),
            action(
                "can_manage_source_system",
                "Create and configure Source Systems",
                context="Source-wide settings, Application Domain and Data Domain assignments, Application Owner metadata, and scan modes are administrator-managed.",
            ),
            action(
                "can_edit_source_system_description",
                "Edit Source System descriptions",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Application Domain Owners can edit descriptions in their owned branch, including descendants. The Application Owner named on a Source System has no independent configuration authority.",
            ),
            action(
                "can_manage_source_system_connection",
                "Read, configure or test connections",
                context="Includes draft tests, credential replacement and connection disablement. Reads return redacted settings.",
            ),
            action(
                "can_manage_source_system_schedule", "Read or change scan schedules"
            ),
            action(
                "can_manage_source_system_lineage_schedule",
                "Schedule, test or run standalone lineage",
                context="The standalone Unity Catalog lineage workflow is administrator-only.",
            ),
            action(
                "can_manage_source_system_lineage_settings",
                "Read or change lineage collection settings",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="The lineage-settings endpoint uses Source operation authority for the owned branch. Standalone lineage scheduling and extraction use separate administrator checks.",
            ),
            action(
                "can_scan_source_system",
                "Run scans with saved settings",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Application Domain Owners can start supported saved metadata scans in their owned branch. Manual Sources do not scan. Soda scans require administrator authority.",
            ),
            action(
                "can_read_source_system_scan_history",
                "View scan history, progress and diagnostics",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Source-specific history follows branch operation authority. The global scan queue is administrator-only.",
            ),
            action(
                "can_manage_source_system_scan_queue",
                "Manage the global scan queue or cancel runs",
            ),
            action(
                "can_override_source_system_scan_scope",
                "Override a scan's discovery scope",
                context="Owners must use the saved configuration. Connector-specific validation still applies to administrator overrides.",
            ),
            action(
                "can_discover_source_system_catalogs",
                "Discover catalogues for mapping",
                context="Mapping workspace discovery reads provider metadata. It does not import Asset records.",
            ),
            action(
                "can_manage_source_system_catalog_mappings",
                "Review, validate or edit Mapping Catalogs rules",
                context="Administrators review Include and Exclude rules and Data Domain assignments. Shared-ownership Unity Catalog sources use linked mappings. A directly assigned Unity Catalog connection derives ownership from its Data Domain.",
            ),
            action(
                "can_manage_source_system_scan_rules",
                "Manage source-wide scan rules and draft policies",
                context="Includes supported namespace and assignment rules, evaluation previews and draft discard. Filter Group delegation does not grant source-wide policy authority.",
            ),
            action(
                "can_publish_source_system_scan_policy",
                "Publish a source scan policy",
                context="Publication requires a current reviewed draft and applies the source-wide rules. Scans retain the policy version they were queued with.",
            ),
            action(
                "can_manage_source_system_filter_groups",
                "Create or manage Filter Groups and members",
                context="Administrators connect each group, manage explicit membership and can enable, disable or delete the group.",
            ),
            action(
                "can_read_source_system_filter_groups",
                "Inspect assigned Filter Groups and preview filters",
                conditions=FILTER_GROUP_MEMBERSHIP,
                context="Members see only their assigned groups and current configuration. Application Domain responsibility alone gives no group access.",
            ),
            action(
                "can_edit_source_system_filter_rules",
                "Save or activate Filter Group exclusions",
                conditions=FILTER_GROUP_MEMBERSHIP,
                context="The group must be active and connected to a published inclusion. Delegates can narrow scanning within that inclusion. Validate and save activates the version.",
            ),
            action(
                "can_read_source_system_filter_rule_history",
                "Read historical Filter Group rule versions",
                context="Members can see their current configuration; historical versions require administrator authority.",
            ),
            action(
                "can_suspend_source_system_inherited_domain",
                "Change filters that suspend inherited ownership",
                context="Only administrators can change exclusions that suspend an inherited Data Domain. Explicit Asset assignments are retained.",
            ),
            action(
                "can_override_source_system_asset_assignment",
                "Override an individual Asset's Data Domain",
                context="Administrators can change individual assignments after active Source jobs finish. The override does not change Source System ownership.",
            ),
            action(
                "can_manage_source_system_assets",
                "Maintain Assets through a Source System",
                ASSET_METADATA,
                context="Custodians and Engineers inherit Asset maintenance down their assigned Application Domain branches. They do not thereby gain Source System configuration rights.",
            ),
            action(
                "can_move_source_system_asset_inventory",
                "Move registered Asset inventory between Sources",
                context="The managed branch transfer validates the destination and checks reviewed Asset identity and name conflicts.",
            ),
            action(
                "can_reconcile_source_system_assets",
                "Review or resolve Unity Catalog reconciliation",
                context="Administrators review retained discovery evidence and confirm lifecycle decisions on the affected Asset branch.",
            ),
            action(
                "can_deactivate_source_system",
                "Deactivate a Source System",
                context="Deactivation retains its Assets and prevents new discovery writes.",
            ),
            action(
                "can_delete_source_system",
                "Permanently remove a Source System",
                context="Permanent removal deletes the Source's technical inventory and revokes queued or running work. Shared business records and immutable release snapshots are retained.",
            ),
            scope_note="Application Domain Owners can operate eligible Sources in their owned branch. Filter Group access follows explicit membership.",
        ),
        experience(
            "Application Domains",
            action(
                "can_read_application_domain",
                "Browse Application Domains and technical contacts",
                SIGNED_IN,
                context="In public catalogue mode, visitors can browse domain metadata, direct Source Systems and technical contacts.",
            ),
            action(
                "can_read_managed_application_domains",
                "Open the administrative domain inventory",
            ),
            action(
                "can_create_application_domain",
                "Create Application Domains",
                context="Administrators choose the initial accountable owner and an eligible parent.",
            ),
            action(
                "can_manage_application_domain",
                "Edit or reparent an Application Domain",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Authority follows canonical ownership of the exact domain being edited. Reparenting must satisfy hierarchy rules.",
            ),
            action(
                "can_delete_application_domain",
                "Delete an Application Domain branch",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Deleting an owned domain removes its branch while preserving users. Ownership of an ancestor does not authorize an independent delete of another owner's child record.",
            ),
            action(
                "can_transfer_application_domain_ownership", "Transfer domain ownership"
            ),
            action(
                "can_assign_application_domain_custodians",
                "Assign or remove Data Custodians",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="The canonical owner of the exact Application Domain or an administrator manages assignments.",
            ),
            action(
                "can_assign_application_domain_engineers",
                "Assign or remove Data Engineers",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Engineers and Custodians can coexist. Each assignment is independent.",
            ),
            action(
                "can_maintain_application_domain_assets",
                "Maintain Asset metadata in an assigned branch",
                ASSET_METADATA,
                context="Custodians and Engineers inherit maintenance through canonical Source System assignments in the domain and its descendants.",
            ),
            action(
                "can_operate_source_system",
                "Operate eligible Sources in an owned branch",
                APPLICATION_DOMAIN_MANAGEMENT,
                context="Includes Source descriptions, eligible saved scans, and source-specific history. Source configuration and Filter Group administration remain separate.",
            ),
            scope_note="Domain-record and roster authority apply to the exact Application Domain. Source operations and Asset custody can inherit down their authorized branches.",
        ),
        experience(
            "Tags",
            action(
                "can_read_tags",
                "Browse Tag definitions",
                SIGNED_IN,
                context="Signed-in users can list and read active and inactive definitions. Public discovery follows public visibility rules.",
            ),
            action(
                "can_read_tag_assignments",
                "Read Tags and tagged records",
                SIGNED_IN,
                context="Results, assignment listings and entity Tags follow the read scope of the tagged record.",
            ),
            action(
                "can_manage_tags",
                "Create, edit, deactivate or delete Tag definitions",
                context="Deactivation preserves existing links. Deletion removes the definition and its links.",
            ),
            action(
                "can_assign_tags",
                "Assign or remove Tags",
                (*CATALOGUE, *ASSET_METADATA_ROLES),
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward"),
                    "Use Case domain functional owner",
                ),
                context="Business Terms, Glossaries, Data Products, Use Cases and domain CDEs use exact-domain governance. Use Cases also accept the domain functional owner. Assets accept custody in the Source System’s Application Domain branch or governance in the Asset’s effective Data Domain. Enterprise CDEs require an administrator. Archived Terms and retired CDEs are read-only.",
            ),
            scope_note="Tag definitions are shared across Marketplace. Assignment rights follow the record being tagged.",
        ),
        experience(
            "Classifications",
            action(
                "can_read_classifications",
                "Browse classification levels",
                SIGNED_IN,
            ),
            action(
                "can_read_classification_assignments",
                "Read direct assignments",
                SIGNED_IN,
                context="Assignment lists are limited to readable targets.",
            ),
            action(
                "can_read_effective_classifications",
                "Read effective classifications",
                SIGNED_IN,
                context="Includes single-record and batch reads. Private inheritance sources are redacted.",
            ),
            action(
                "can_discover_classified_records",
                "Browse classified records and counts",
                SIGNED_IN,
                context="Catalogue visibility applies to results and counts. Discovery distinguishes direct and effective classifications.",
            ),
            action(
                "can_manage_classification_assignments",
                "Assign, change or remove direct classifications",
                context="Targets are Data Assets, Data Products, Critical Data Elements and Tags. Contribution rules apply to governed records.",
            ),
            action(
                "can_review_classification_impact",
                "Preview changes and inspect propagation",
                context="Downstream impact previews and propagation summaries use the same administrator authority as direct assignments.",
            ),
            scope_note="The four confidentiality levels are fixed. Effective classification is calculated from direct and inherited designations.",
        ),
        experience(
            "Business Values",
            action(
                "can_manage_business_value",
                "Create, edit or remove values",
                CATALOGUE,
                context="Authority follows the parent Use Case, including its Data Domain functional owner.",
            ),
        ),
        experience(
            "Technical Metadata",
            action(
                "can_administer_technical_metadata", "Administer technical metadata"
            ),
        ),
        experience(
            "Data Management Maturity",
            action(
                "can_read_data_management_maturity",
                "Read maturity analysis",
                MATURITY_ROLES,
            ),
        ),
        experience(
            "Personal Account and Activity",
            action(
                "can_manage_own_profile",
                "Update your own profile and start page",
                SIGNED_IN,
                context="Account status and platform roles have separate administrator controls.",
            ),
            action(
                "can_read_marketplace_activity_feed",
                "Browse the Marketplace activity feed",
                SIGNED_IN,
                context="The feed filters by visible subjects and applicable record permissions.",
            ),
            action(
                "can_manage_marketplace_activity",
                "Read, create, edit or delete eligible personal activity records",
                conditions=dict.fromkeys(
                    ("guest", "central_data_steward"), "Own activity"
                ),
                context="Administrators can manage activity across users. Record access and subject visibility still apply.",
            ),
        ),
        experience(
            "Audit and Monitoring",
            action("can_read_audit_log", "View the Audit log"),
            action(
                "can_search_audit_explorer",
                "Search audit records and view statistics",
            ),
            action(
                "can_read_audit_event_detail",
                "Inspect audit event and change details",
            ),
            action(
                "can_export_audit_records",
                "Export audit records",
                context="Export uses the authorized search snapshot and configured row limits.",
            ),
            action(
                "can_read_mcp_log",
                "View MCP invocation outcomes",
                context="Includes caller identity and successful, failed or denied tool calls.",
            ),
        ),
        PermissionReferenceExperience(
            label="External Agents and Applications",
            scope_note="Agents use a Data Domain role and explicit tool grants. Applications use operation grants for their registered Data Domain.",
            actions=[
                action(
                    "can_manage_external_agents",
                    "Configure external agents and tool grants",
                ),
                action(
                    "can_manage_external_agent_tokens",
                    "Issue, rotate, expire or revoke agent tokens",
                ),
                action(
                    "can_read_external_agent_audit",
                    "Inspect external agent invocation receipts",
                ),
                action(
                    "can_manage_external_applications",
                    "Register and configure external applications",
                ),
                action(
                    "can_manage_external_application_tokens",
                    "Issue, rotate, expire or revoke application tokens",
                ),
            ],
            agent_roles=[
                PermissionReferenceAgentRole(
                    label="Reader",
                    context="Read tools require explicit grants and follow each tool’s visibility and scope.",
                    example_grants=["data_management_search", "data_asset_get_lineage"],
                ),
                PermissionReferenceAgentRole(
                    label="Steward",
                    context="Can exercise stewardship authority in the assigned Data Domain when a tool and its workflow allow it.",
                    example_grants=["use_case_create"],
                ),
                PermissionReferenceAgentRole(
                    label="Lead Data Steward",
                    context="Can exercise lead stewardship and eligible publication authority in the assigned Data Domain. Product ownership acceptance remains personal.",
                    example_grants=[
                        "data_product_validate_publication",
                        "data_product_publish",
                    ],
                ),
            ],
            application_actions=[
                PermissionReferenceApplicationAction(
                    name="can_use_application_data_product_publication_api",
                    label="Read, create, validate and publish programmatic Data Products",
                    required_grants=sorted(PUBLICATION_PERMISSIONS),
                    context="These grants describe the complete Product workflow, not an authentication prerequisite. Each operation requires only its own selected permission and supporting grants from the application API catalogue; read-only and draft-only applications remain supported. Data Domain, Product state and ownership checks still apply.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_read_application_catalog_scan_scope",
                    label="Read eligible catalogue scan scope",
                    required_grants=["catalog_scan_scope_read"],
                    context="Scope describes eligible Sources and catalogs in the application’s Data Domain.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_submit_application_catalog_scan",
                    label="Queue a catalogue scan",
                    required_grants=["catalog_scan_submit"],
                    context="The requested catalog and Source System must belong to the authorized scan scope.",
                ),
                PermissionReferenceApplicationAction(
                    name="can_read_application_catalog_scan_job",
                    label="Read a catalogue scan job",
                    required_grants=["catalog_scan_job_read"],
                    context="The job must belong to the calling application and its current authorized Data Domain.",
                ),
            ],
        ),
        experience(
            "Platform Administration",
            action("can_manage_users", "Manage accounts and platform roles"),
            action("can_change_user_account_status", "Disable or re-enable accounts"),
            action("can_delete_user_account", "Delete eligible user accounts"),
            action("can_manage_platform_branding", "Manage branding and appearance"),
            action(
                "can_read_semantic_service_status",
                "Inspect semantic services and index status",
            ),
            action(
                "can_manage_semantic_services",
                "Prepare or start semantic services",
                context="Embedding and indexing actions use the deployment’s configured services.",
            ),
        ),
    ],
)
