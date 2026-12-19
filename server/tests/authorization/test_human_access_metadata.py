"""Human API documentation distinguishes contextual authority from broad role labels."""

import pytest
from fastapi.routing import APIRoute, iter_route_contexts

from app.authorization import policy
from app.authorization.human_access_metadata import (
    BINDINGS,
    HumanOperationAccess,
    operation_access,
)
from app.data_issues.authorization import (
    DATA_ISSUE_PERMISSION_ROLES,
    DataIssuePermission,
    issue_rights,
)
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContractDataProduct
from app.main import app
from app.users.model import User


def documented(path: str, method: str = "get") -> HumanOperationAccess:
    # Assertions inspect the published contract rather than a second documentation fixture.
    return HumanOperationAccess.model_validate(
        app.openapi()["paths"][path][method]["x-human-authorization"]
    )


def test_every_human_operation_has_an_exact_reviewed_binding():
    # Missing and obsolete bindings fail review; new routes cannot inherit a verb-based policy guess.
    schema = app.openapi()
    assert schema["x-human-authorization-version"] == 1
    handlers = set()
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if not isinstance(route, APIRoute) or not route.include_in_schema:
            continue
        for method in context.methods or ():
            operation = schema["paths"][context.path][method.lower()]
            human = next(
                (
                    caller
                    for caller in operation["x-access"]["alternatives"]
                    if caller["caller"] == "human"
                ),
                None,
            )
            if human is None:
                assert "x-human-authorization" not in operation
                continue
            endpoint = route.endpoint
            key = endpoint.__module__, endpoint.__name__
            handlers.add(key)
            access = HumanOperationAccess.model_validate(
                operation["x-human-authorization"]
            )
            assert access.rule == BINDINGS[key]
            assert access.actions and access.requirements and access.domain_scope
            assert "Role-grant alternatives:" in operation["description"]
            assert not any(
                condition.startswith("Enabled browser-session User; resource action")
                for condition in human["conditions"]
            )
            assert human["domain_scope"] == access.domain_scope
            assert human["human_approval"] == access.human_approval
    assert handlers == set(BINDINGS)


def test_new_human_handlers_cannot_receive_generic_authorization_documentation():
    # An unreviewed route blocks schema publication instead of claiming anonymous or broad access.
    with pytest.raises(RuntimeError, match="Missing reviewed human authorization"):
        operation_access("app.future.router", "unreviewed", "GET", "/future")


def test_domain_editor_counts_require_the_same_admin_inventory_access_as_statistics():
    # Both views include private and draft records, even when limited to one Domain.
    for path in ("/admin/domain-statistics", "/admin/domain-statistics/{domain_id}"):
        assert documented(path).rule == "can_read_data_domain_admin_inventory"


def test_incoming_tag_and_contract_workflows_have_exact_access_documentation():
    # Main's new entry points retain visibility, requester-only editing and approval boundaries after integration.
    overview = documented("/tags/overview")
    assert overview.rule == "@tag_overview"
    assert "Only administrators receive inactive" in (overview.actions[0].context or "")
    prepared = documented("/data-use-contract-access-requests", "post")
    assert prepared.rule == "can_submit_data_use_contract"
    assert "does not submit a Contract" in " ".join(prepared.requirements)
    edited = documented("/data-use-contract-access-requests/{review_id}", "put")
    assert edited.actions[0].grants == []
    assert "rotates the confirmation key" in " ".join(edited.requirements)
    amendment = documented(
        "/data-use-contracts/{contract_id}/revisions/bundle-amendments", "post"
    )
    assert amendment.rule == "can_submit_data_use_contract_amendment"
    assert amendment.actions[0].grants == []


def test_readable_asset_editor_projection_does_not_claim_write_custody():
    # Opening an Asset projection must not be documented as permission to save an edit.
    read = documented("/data-assets/{asset_id}/edit")
    write = documented("/assets/{asset_id}", "patch")
    assert read.rule == "can_read_data_asset"
    assert "readable Asset projection" in " ".join(read.requirements)
    assert write.rule == "@asset_update"


def test_private_glossary_owner_read_does_not_authorize_editor_or_publication():
    # Private ownership is a read exception; editing and publishing use distinct exact-domain teams.
    read = documented("/business-terms/{term_id}")
    working = documented("/business-terms/{term_id}/working")
    publish = documented("/business-terms/{term_id}/working/publish", "post")
    assert "glossary owner" in (read.actions[0].context or "").lower()
    assert set(working.actions[0].grants) == {
        "admin",
        "steward",
        "lead_data_steward",
        "data_domain_owner",
    }
    assert working.actions[0].conditions == {}
    assert set(publish.actions[0].grants) == {
        "admin",
        "lead_data_steward",
        "data_domain_owner",
    }
    assert "editor GET requires Term management" in " ".join(working.requirements)
    assert "no parent/child inheritance" in working.domain_scope


def test_named_owner_and_copied_approver_have_no_ordinary_admin_bypass():
    # The reference's empty unconditional grants agree with actual identity predicates.
    administrator = User(
        id=901,
        username="admin",
        password="unused",
        email="admin@example.test",
        role="admin",
    )
    product = DataProduct(data_product_owner_id=902, pending_data_product_owner_id=903)
    assignment = DataUseContractDataProduct(data_product_owner_id=902)
    assert not policy.can_acknowledge_data_product_ownership(product, administrator)
    assert not policy.can_decide_data_use_contract_approval(assignment, administrator)
    assert policy.can_override_data_use_contract_approval(administrator)
    acknowledge = documented(
        "/data-products/{product_id}/acknowledge-ownership", "post"
    )
    approve = documented(
        "/data-use-contracts/{contract_id}/data-products/{data_product_id}/approve",
        "post",
    )
    override = documented(
        "/data-use-contracts/{contract_id}/data-products/{data_product_id}/admin-approve",
        "post",
    )
    assert acknowledge.actions[0].grants == approve.actions[0].grants == []
    assert override.actions[0].grants == ["admin"]
    assert "admin alone is insufficient" in " ".join(acknowledge.human_approval)
    assert "copied at submission" in " ".join(approve.human_approval)
    assert "not authority to reject" in " ".join(override.human_approval)


def test_issue_participation_progress_and_approval_remain_distinct():
    # Reporter intake exceptions and exact-domain role grants mirror the actual Issue policy.
    reporter = User(
        id=901,
        username="reporter",
        password="unused",
        email="reporter@example.test",
        role="guest",
    )
    issue = DataIssue(reporter_id=reporter.id, status="NEW")
    assert issue_rights(reporter, issue, set())[DataIssuePermission.EDIT]
    issue.status = "IN_PROGRESS"
    assert not issue_rights(reporter, issue, set())[DataIssuePermission.EDIT]
    edit = documented("/data-issues/{issue_id}", "patch")
    verify = documented("/data-issues/{issue_id}/verify-and-close", "post")
    assert "New and Triage" in (edit.actions[0].context or "")
    assert set(verify.actions[0].grants) == set(
        DATA_ISSUE_PERMISSION_ROLES[DataIssuePermission.VERIFY]
    )
    assert "steward" not in verify.actions[0].grants
    assert "named action assignee" in edit.domain_scope


def test_technical_custody_is_not_data_domain_stewardship_or_named_ownership():
    # Source-wide administration, branch operation, Asset editing and quality maintenance have different grants.
    asset = documented("/assets/{asset_id}", "patch")
    connection = documented("/source-systems/{system_id}/connection", "put")
    description = documented("/source-systems/{system_id}", "patch")
    quality = documented("/data-quality/checks/{check_id}", "patch")
    assert set(asset.actions[0].grants) == {"admin", "data_custodian", "data_engineer"}
    assert connection.actions[0].grants == ["admin"]
    assert set(description.actions[0].grants) == {"admin", "application_domain_owner"}
    assert "description" in " ".join(description.requirements)
    assert {"steward", "data_custodian", "data_engineer"} <= set(
        quality.actions[0].grants
    )
    assert "canonical Application Domain and descendants" in asset.domain_scope


def test_personal_import_and_comment_exceptions_are_explicit():
    # Account authorship and administrator status do not grant ownership of another user's private work.
    chat = documented("/agent/conversations/{conversation_id}")
    upload = documented("/glossaries/{glossary_id}/excel-imports/{import_id}")
    edit_comment = documented("/comments/{identity}", "patch")
    remove_comment = documented("/comments/{identity}", "delete")
    assert chat.actions[0].grants == []
    assert "administrators do not inherit" in (chat.actions[0].context or "")
    assert "including for administrators" in " ".join(upload.requirements)
    assert edit_comment.actions[0].grants == []
    assert "even for the comment author" in (remove_comment.actions[0].context or "")


def test_staged_validation_and_filtered_target_lookups_document_their_real_gate():
    # A POST preview can require ownership while a GET target lookup can return a filtered empty page.
    validation = documented(
        "/data-use-contracts/{contract_id}/revisions/validate", "post"
    )
    targets = documented("/business-terms/{term_id}/reference-targets")
    history = documented(
        "/source-systems/{system_id}/filter-groups/{group_id}/policies"
    )
    assert "no administrator bypass" in (validation.actions[0].context or "")
    assert validation.actions[0].grants == []
    assert "only eligible" in (validation.actions[0].context or "")
    assert "filtered to Collections" in (targets.actions[0].context or "")
    assert "active version" in (history.actions[0].context or "")


def test_term_draft_fields_and_concurrency_are_not_blanket_edit_permissions():
    # Draft governance cannot transfer ownership or bypass the exact revision and current ETag.
    save = documented("/business-terms/{term_id}/working", "put")
    requirements = " ".join(save.requirements)
    assert "business_term_owner_id requires admin" in requirements
    assert "even when it names the current owner" in requirements
    assert "Saving never publishes" in requirements
    for code in ("428", "400", "412"):
        assert code in requirements


@pytest.mark.parametrize(
    ("path", "method"),
    [
        ("/business-terms/{term_id}/working", "put"),
        ("/business-terms/{term_id}/working", "delete"),
        ("/business-terms/{term_id}/working/publish", "post"),
        ("/business-terms/{term_id}/archive", "post"),
        ("/business-terms/{term_id}/restore", "post"),
    ],
)
def test_human_term_write_schema_requires_the_services_etag(path, method):
    # Swagger must not invite unguarded writes merely because the service owns the missing-header response.
    operation = app.openapi()["paths"][path][method]
    header = next(p for p in operation["parameters"] if p["name"] == "If-Match")
    assert header["required"] is True
    assert header["schema"] == {"type": "string"}
    assert {"400", "412", "428"} <= operation["responses"].keys()
