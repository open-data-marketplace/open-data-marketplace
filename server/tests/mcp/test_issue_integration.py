"""API-policy agent Issue workflows preserve legacy grants and keep decisions human-only."""

import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.business_terms import service as terms
from app.business_terms.schemas import BusinessTermCreate
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_issues import service
from app.data_issues.model import (
    DataIssue,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueSubject,
)
from app.data_issues.schemas import PlanCommand, ReasonCommand
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation, ExternalAgent
from app.external_agents.permissions import ISSUE_API_TOOLS
from app.glossaries.model import Glossary
from app.mcp.catalog import build_catalog
from app.mcp.issue_integration import integration_actor
from app.mcp.service import resolve_principal
from app.mcp.tools import mcp
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.mcp.test_glossary_authoring import invoke, problem
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, negotiate
from tests.mcp.test_search_pool_postgresql import world as world


@pytest.fixture
def api(world, mounted_client):
    # A Reader gets only the explicitly selected new API-policy grants; old stewardship authority is unchanged.
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = [*ISSUE_API_TOOLS, "data_issue_create"]
        domain = agent.domain_id
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    return domain


def report(client, domain, **changes):
    # Fixed-domain intake names only reviewed subjects and keeps the UUID stable for identical retries.
    return invoke(
        client,
        "data_issue_report",
        **{
            **dict(
                title="Scoped concern",
                description="Reviewed concern",
                request_key=str(uuid4()),
                subjects=[
                    {
                        "subject_type": "data_domain",
                        "subject_id": domain,
                        "role": "PRIMARY",
                    }
                ],
                confirmed=True,
            ),
            **changes,
        },
    )


def read(client, identity):
    # Every mutation refreshes the API projection/version instead of assuming a previous outcome.
    return invoke(client, "data_issue_get_workspace", data_issue_id=identity)["result"][
        "structuredContent"
    ]


def progress(client, identity, action, **values):
    # The discriminated command union cannot represent approval decisions or arbitrary status updates.
    current = read(client, identity)
    return invoke(
        client,
        "data_issue_update_progress",
        data_issue_id=identity,
        confirmed=True,
        update={"action": action, "expected_version": current["version"], **values},
    )


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_real_wire_intake_evidence_progress_and_human_plan(
    world, mounted_client, api, protocol
):
    # Full API-policy workflow works for Reader agents while preserving human accountability and review gates.
    negotiate(mounted_client, protocol)
    key = str(uuid4())
    value = report(mounted_client, api, request_key=key)["result"]["structuredContent"]
    assert (
        value["data_domain"]["id"] == api
        and value["reporter"] is None
        and value["owner"] is None
    )
    assert value["allowed_actions"] == [] and value["status"] == "NEW"
    identity = value["id"]
    assert (
        report(mounted_client, api, request_key=key)["result"]["structuredContent"][
            "id"
        ]
        == identity
    )
    evidence = invoke(
        mounted_client,
        "data_issue_add_evidence",
        data_issue_id=identity,
        expected_version=value["version"],
        evidence_type="INVESTIGATION",
        explanation="Reviewed source",
        external_url="https://example.test/source",
        confirmed=True,
    )["result"]["structuredContent"]
    assert evidence["submitted_by"] is None and "attachment_ref" not in evidence
    evidence_page = invoke(
        mounted_client, "data_issue_list_evidence", data_issue_id=identity, limit=1
    )["result"]["structuredContent"]
    assert (
        evidence_page["total"] == 1
        and evidence_page["items"][0]["id"] == evidence["id"]
    )
    edited = progress(mounted_client, identity, "edit", root_cause="Source mismatch")[
        "result"
    ]["structuredContent"]
    assert edited["root_cause"] == "Source mismatch"
    # API-authorized intake replay can read current progress because it explicitly holds the read grant.
    assert (
        report(mounted_client, api, request_key=key)["result"]["structuredContent"][
            "root_cause"
        ]
        == "Source mismatch"
    )
    assert (
        progress(mounted_client, identity, "planning", priority="high")["result"][
            "structuredContent"
        ]["priority"]
        == "high"
    )
    assert (
        progress(mounted_client, identity, "start_triage")["result"][
            "structuredContent"
        ]["status"]
        == "TRIAGE"
    )
    assert progress(mounted_client, identity, "block", reason="Waiting")["result"][
        "structuredContent"
    ]["blocked"]
    assert not progress(mounted_client, identity, "unblock", reason="Ready")["result"][
        "structuredContent"
    ]["blocked"]
    assert (
        problem(progress(mounted_client, identity, "start", reason="Start"))["code"]
        == "changed"
    )
    with world.sessions() as db:
        human = db.get_one(User, world.human_id)
        human.role = "admin"
        set_audit_actor(db, human)
        db.commit()
        issue = db.get_one(DataIssue, identity)
        service.plan_issue(
            db,
            human,
            identity,
            PlanCommand(
                expected_version=issue.row_version,
                owner_id=human.id,
                category="GOVERNANCE",
                acceptance_criteria="Source corrected",
                reason="Human-reviewed plan",
            ),
        )
    assert (
        progress(mounted_client, identity, "start", reason="Begin planned work")[
            "result"
        ]["structuredContent"]["status"]
        == "IN_PROGRESS"
    )
    assert (
        problem(
            progress(
                mounted_client, identity, "submit_for_verification", reason="Ready"
            )
        )["code"]
        == "invalid_input"
    )
    progress(mounted_client, identity, "edit", resolution_summary="Corrected source")
    final = progress(
        mounted_client,
        identity,
        "submit_for_verification",
        reason="Ready for human review",
    )["result"]["structuredContent"]
    assert (
        final["status"] == "VERIFICATION"
        and final["verification_result"] is None
        and final["closed_at"] is None
    )
    with world.sessions() as db:
        events = list(
            db.scalars(
                select(DataIssueEvent).where(DataIssueEvent.issue_id == identity)
            )
        )
        assert any(
            row.actor_kind == "agent"
            and row.actor_id == world.agent_id
            and row.event_type == "EVIDENCE_ADDED"
            for row in events
        )
        assert any(
            row.actor_kind == "user" and row.actor_id == world.human_id
            for row in events
        )
        assert all(row.actor_kind in {"agent", "user"} for row in events)


@pytest.mark.parametrize(
    "action",
    [
        "assign",
        "plan",
        "verify",
        "reject_verification",
        "close",
        "reopen",
        "accept_risk",
    ],
)
def test_approval_decisions_have_no_mcp_command(world, mounted_client, api, action):
    # Full new grants still cannot express any human ownership or approval decision.
    value = report(mounted_client, api)["result"]["structuredContent"]
    assert (
        problem(progress(mounted_client, value["id"], action, reason="Forged"))["code"]
        == "invalid_input"
    )
    with world.sessions() as db:
        actor = integration_actor(
            db,
            resolve_principal(db, None, mounted_client.headers["Authorization"]),
            "data_issue_update_progress",
        )
        issue = db.get_one(DataIssue, value["id"])
        with pytest.raises(HTTPException) as denied:
            service.require(db, actor, issue, service.IssuePermission.ASSIGN)
        assert denied.value.status_code == 403
        with pytest.raises(HTTPException) as denied:
            service._command(
                db,
                actor,
                issue.id,
                ReasonCommand(
                    expected_version=issue.row_version, reason="Forged close"
                ),
                "CLOSED",
                "CLOSED",
            )
        assert denied.value.status_code == 403


def test_scope_filters_counts_hidden_subjects_and_related_ids(
    world, mounted_client, api
):
    # Foreign domain or hidden affected context excludes the complete Issue before counting.
    value = report(mounted_client, api)["result"]["structuredContent"]
    with world.sessions.begin() as db:
        set_audit_actor(db, db.get_one(User, world.human_id))
        foreign = Domain(
            name="Foreign", description="", functional_owner_id=world.human_id
        )
        db.add(foreign)
        db.flush()
        hidden = DataIssue(
            title="Scoped hidden",
            description="Hidden",
            data_domain_id=api,
            severity="medium",
            priority="medium",
            origin="MANUAL",
        )
        db.add(hidden)
        db.flush()
        db.add(
            DataIssueSubject(
                issue_id=hidden.id, role="AFFECTED", data_domain_id=foreign.id
            )
        )
        hidden_id = hidden.id
        db.get_one(DataIssue, value["id"]).related_issue_id = hidden.id
    page = invoke(mounted_client, "data_issue_list", search="Scoped", limit=1)[
        "result"
    ]["structuredContent"]
    assert page["total"] == 1 and page["items"][0]["id"] == value["id"]
    assert read(mounted_client, value["id"])["related_issue_id"] is None
    assert (
        problem(
            invoke(mounted_client, "data_issue_get_workspace", data_issue_id=hidden_id)
        )["code"]
        == "not_found_or_forbidden"
    )
    assert (
        problem(
            invoke(mounted_client, "data_issue_list_evidence", data_issue_id=hidden_id)
        )["code"]
        == "not_found_or_forbidden"
    )


def test_new_grants_do_not_reinterpret_legacy_creation(world, mounted_client, api):
    # Existing Reader stewardship grants remain denied even when the new API workflow is explicitly granted.
    old = invoke(
        mounted_client,
        "data_issue_create",
        title="Legacy",
        description="Legacy",
        data_domain_id=api,
        request_key=str(uuid4()),
        confirmed=True,
    )
    assert problem(old)["code"] == "not_found_or_forbidden"
    value = report(mounted_client, api)["result"]["structuredContent"]
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = ["data_issue_create"]
    assert (
        invoke(mounted_client, "data_issue_get_workspace", data_issue_id=value["id"])[
            "error"
        ]["code"]
        == -32602
    )
    assert (
        invoke(mounted_client, "data_issue_report", title="No grant")["error"]["code"]
        == -32602
    )


def test_version_and_contribution_checks_preserve_reads(world, mounted_client, api):
    # Stale evidence/progress cannot overwrite a newer revision; paused writes leave independent reads intact.
    value = report(mounted_client, api)["result"]["structuredContent"]
    progress(mounted_client, value["id"], "edit", description="New narrative")
    assert (
        problem(
            invoke(
                mounted_client,
                "data_issue_add_evidence",
                data_issue_id=value["id"],
                expected_version=value["version"],
                evidence_type="LINK",
                explanation="Stale",
                confirmed=True,
            )
        )["code"]
        == "changed"
    )
    with world.sessions.begin() as db:
        db.add(DomainFeatureScope(domain_id=api, quality_remediation_enabled=False))
    assert read(mounted_client, value["id"])["description"] == "New narrative"
    assert (
        problem(progress(mounted_client, value["id"], "start_triage"))["code"]
        == "domain_contribution_disabled"
    )


def test_failed_commit_rolls_back_issue_and_success_receipt(world, mounted_client, api):
    # An Issue/event or evidence write cannot leave a success receipt after persistence fails.
    def fail_commit(db):
        # Fail at the transaction boundary after intake has staged its immutable revision.
        if (
            db.scalar(select(DataIssue.id).where(DataIssue.title == "Fail commit"))
            is not None
        ):
            raise IntegrityError("controlled failure", {}, RuntimeError("PRIVATE"))

    event.listen(Session, "before_commit", fail_commit)
    try:
        assert (
            problem(report(mounted_client, api, title="Fail commit"))["code"]
            == "changed"
        )
    finally:
        event.remove(Session, "before_commit", fail_commit)
    with world.sessions() as db:
        assert not list(db.scalars(select(DataIssue)))
        assert not list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name == "data_issue_report",
                    AgentInvocation.status_code == 200,
                )
            )
        )


def test_human_sessions_cannot_borrow_api_policy(world, mounted_client, api):
    # Human administrators retain their normal API workflow rather than assuming an independently granted agent policy.
    value = report(mounted_client, api)["result"]["structuredContent"]
    with world.sessions.begin() as db:
        db.get_one(User, world.human_id).role = "admin"
    mounted_client.headers.pop("Authorization", None)
    mounted_client.headers["Origin"] = ORIGIN
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    assert (
        problem(
            invoke(
                mounted_client, "data_issue_get_workspace", data_issue_id=value["id"]
            )
        )["code"]
        == "not_found_or_forbidden"
    )


def test_api_asset_scope_does_not_change_legacy_product_membership(
    world, mounted_client, api
):
    # API intake accepts an unlinked domain Asset; legacy stewardship intake keeps its existing narrower Asset scope.
    with world.sessions.begin() as db:
        set_audit_actor(db, db.get_one(User, world.human_id))
        source = SourceSystem(
            code="issue-api-source",
            name="Issue API source",
            source_type="mysql",
            data_domain_id=api,
            is_active=True,
        )
        db.add(source)
        db.flush()
        kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        asset = Asset(
            name="Unlinked",
            external_qualified_name="issue.api.unlinked",
            asset_type_id=kind,
            source_system_id=source.id,
        )
        db.add(asset)
        db.flush()
        identity = asset.id
        db.get_one(ExternalAgent, world.agent_id).domain_role = "steward"
    subjects = [{"subject_type": "asset", "subject_id": identity, "role": "PRIMARY"}]
    created = report(mounted_client, api, subjects=subjects)["result"][
        "structuredContent"
    ]
    assert created["primary_subject"]["subject_id"] == identity
    legacy = invoke(
        mounted_client,
        "data_issue_create",
        title="Legacy unlinked",
        description="Concern",
        data_domain_id=api,
        subjects=subjects,
        request_key=str(uuid4()),
        confirmed=True,
    )
    assert problem(legacy)["code"] == "not_found_or_forbidden"


def test_evidence_scope_hides_unpublished_revision_before_counting(
    world, mounted_client, api
):
    # Historical evidence pointers never expose unpublished meaning through integration listing or append operations.
    value = report(mounted_client, api)["result"]["structuredContent"]
    with world.sessions.begin() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        glossary = Glossary(
            name="Vocabulary", description="", domain_id=api, glossary_owner_id=human.id
        )
        db.add(glossary)
        db.flush()
        term = terms.stage_draft_term(
            db,
            BusinessTermCreate(
                glossary_id=glossary.id,
                name="Private draft",
                definition="Not published",
                business_term_owner_id=human.id,
            ),
            human,
        )
        revision = term.working_revision_id
        db.add(
            DataIssueEvidence(
                issue_id=value["id"],
                evidence_type="INVESTIGATION",
                explanation="PRIVATE_DRAFT",
                submitted_by=human.id,
                business_term_revision_id=revision,
            )
        )
    page = invoke(
        mounted_client, "data_issue_list_evidence", data_issue_id=value["id"]
    )["result"]["structuredContent"]
    assert page["total"] == 0 and page["items"] == []
    assert (
        problem(
            invoke(
                mounted_client,
                "data_issue_add_evidence",
                data_issue_id=value["id"],
                expected_version=read(mounted_client, value["id"])["version"],
                evidence_type="INVESTIGATION",
                explanation="Hidden",
                business_term_revision_id=revision,
                confirmed=True,
            )
        )["code"]
        == "not_found_or_forbidden"
    )


def test_catalogue_distinguishes_issue_ids_from_evidence_record_ids():
    # Navigation uses the actual Issue foreign key, never an unrelated evidence row's integer ID.
    entries = {row.name: row for row in build_catalog(asyncio.run(mcp.get_tools()))}
    listed = entries["data_issue_list"].returned_identifiers
    assert any(
        row.path == "items[].id" and row.entity_type == "data_issue" for row in listed
    )
    evidence = entries["data_issue_add_evidence"].returned_identifiers
    assert any(
        row.path == "issue_id" and row.entity_type == "data_issue" for row in evidence
    )
    assert not any(
        row.path == "id" and row.entity_type == "data_issue" for row in evidence
    )
