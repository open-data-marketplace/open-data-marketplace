"""Persist governed multi-subject MCP intake on an isolated, migrated MySQL database."""

from datetime import date
from typing import get_args
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.application_domains.model import ApplicationDomain
from app.authorization.principal import AgentPrincipal
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.data_issues import service
from app.data_issues.model import (
    SUBJECT_TARGETS,
    DataIssue,
    DataIssueEvent,
    DataIssueSubject,
)
from app.data_issues.schemas import IssueCreate, SubjectRole, SubjectType
from app.data_products.model import DataProductAsset
from app.data_use_contracts.models import DataUseContract
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent
from app.glossaries.model import Glossary
from app.mcp.tools.data_issue_create import DataIssueCreateInput, create_issue
from app.use_cases.model import UseCase, UseCaseActivity
from tests.data_issues.test_data_issue_api_mysql import World
from tests.data_issues.test_data_issue_api_mysql import world as world
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated migrated MySQL ending in _test",
)


@pytest.fixture
def subjects(world: World):
    # All nine typed links use real FKs in the shared intake transaction.
    db = world.db
    app = ApplicationDomain(
        name="Source application",
        description="Authorized application",
        application_domain_owner_id=world.owner.id,
    )
    glossary = Glossary(
        name="Public meaning",
        description="Shared",
        domain_id=world.domain.id,
        glossary_owner_id=world.owner.id,
    )
    use_case = UseCase(
        name="Customer reporting",
        description="Reporting",
        business_objective="Reliable counts",
        type="defensive",
        domain_id=world.domain.id,
        use_case_owner_id=world.owner.id,
    )
    db.add_all([app, glossary, use_case])
    db.flush()
    term = BusinessTerm(
        name="Customer ID",
        definition="Stable identifier",
        glossary_id=glossary.id,
        business_term_owner_id=world.owner.id,
    )
    contract = DataUseContract(
        use_case_activity=UseCaseActivity(
            use_case=use_case,
            name="Test activity",
            description="Use data in this scenario",
        ),
        purpose="Reporting",
        justification="Approved use",
        start_date=date.today(),
        requested_by_user_id=world.owner.id,
    )
    source = db.get(service.SourceSystem, world.asset.source_system_id)
    assert source is not None
    source.application_domain_id = app.id
    db.add_all(
        [
            term,
            contract,
            DataProductAsset(data_product_id=world.product.id, asset_id=world.asset.id),
        ]
    )
    db.commit()
    return {
        "asset": world.asset.id,
        "data_product": world.product.id,
        "business_term": term.id,
        "glossary": glossary.id,
        "data_domain": world.domain.id,
        "application_domain": app.id,
        "source_system": source.id,
        "use_case": use_case.id,
        "data_use_contract": contract.id,
    }


def payload(
    world: World,
    subjects: dict[str, int],
    *,
    kind: SubjectType = "asset",
    role: SubjectRole = "PRIMARY",
    **extra,
):
    # Every scenario supplies explicit intent and its own caller-scoped retry key.
    return DataIssueCreateInput(
        title="Missing identifiers",
        description="Reconciliation found null customer identifiers",
        data_domain_id=world.domain.id,
        category="QUALITY",
        severity="high",
        subjects=[
            service.SubjectWrite(
                subject_type=kind, subject_id=subjects[kind], role=role
            )
        ],
        request_key=uuid4(),
        confirmed=True,
        **extra,
    )


def agent(world: World):
    # The independent principal has no human ID and survives credential rotation.
    row = ExternalAgent(
        name="Issue reporter",
        description="Scoped test",
        domain_id=world.domain.id,
        domain_role="steward",
        enabled=True,
        permissions=["data_issue_create"],
    )
    world.db.add(row)
    world.db.commit()
    return AgentPrincipal(
        row.id, 99, row.name, world.domain.id, "steward", frozenset(row.permissions)
    )


@pytest.mark.parametrize("kind", get_args(SubjectType))
@pytest.mark.parametrize("caller", ["human", "agent"])
def test_all_nine_subjects_persist(world, subjects, kind, caller):
    # The exact subject FK is populated while all other alternative FKs remain null.
    actor = world.reporter if caller == "human" else agent(world)
    result = create_issue(world.db, actor, payload(world, subjects, kind=kind))
    issue = world.db.get(DataIssue, result.data_issue_id)
    assert issue.status == "NEW" and issue.owner_id is None
    assert issue.reporter_id == (world.reporter.id if caller == "human" else None)
    primary = world.db.scalar(
        select(DataIssueSubject).where(
            DataIssueSubject.issue_id == issue.id, DataIssueSubject.role == "PRIMARY"
        )
    )
    assert getattr(primary, kind + "_id") == subjects[kind]
    assert sum(getattr(primary, field) is not None for field in SUBJECT_TARGETS) == 1
    event = world.db.scalar(
        select(DataIssueEvent).where(DataIssueEvent.issue_id == issue.id)
    )
    assert event.actor_kind == ("user" if caller == "human" else "agent")
    assert event.actor_id == (
        world.reporter.id if caller == "human" else actor.agent_id
    )
    assert issue.current_revision_id and event.new_value["creation_request"]["key"]
    assert result.url == f"/#data-issues/{issue.id}"


@pytest.mark.parametrize(
    "roles",
    [
        ["PRIMARY", "AFFECTED"],
        ["PRIMARY", "ROOT_CAUSE"],
        ["PRIMARY", "AFFECTED", "AFFECTED", "ROOT_CAUSE", "ROOT_CAUSE"],
    ],
)
def test_multi_subject_relationships(world, subjects, roles):
    # A single issue retains each role and subject identity, including repeated role cardinalities.
    data = payload(world, subjects, kind="data_product")
    kinds: list[SubjectType] = [
        "data_product",
        "asset",
        "business_term",
        "glossary",
        "source_system",
    ]
    data.subjects = [
        service.SubjectWrite(
            subject_type=kinds[i], subject_id=subjects[kinds[i]], role=role
        )
        for i, role in enumerate(roles)
    ]
    result = create_issue(world.db, world.reporter, data)
    assert [(r.subject_type, r.subject_id, r.role) for r in result.issue.subjects] == [
        (kinds[i], subjects[kinds[i]], role) for i, role in enumerate(roles)
    ]


@pytest.mark.parametrize("role", ["PRIMARY", "AFFECTED", "ROOT_CAUSE"])
def test_accountable_domain_is_independent_domain_subject(world, subjects, role):
    # Human intake allows a different domain as a subject without replacing accountability.
    other = Domain(
        name="Other accountable subject",
        description="Separate",
        functional_owner_id=world.owner.id,
    )
    world.db.add(other)
    world.db.commit()
    subjects["data_domain"] = other.id
    result = create_issue(
        world.db,
        world.reporter,
        payload(world, subjects, kind="data_domain", role=role),
    )
    assert result.issue.data_domain.id == world.domain.id
    assert result.issue.subjects[0].subject_id == other.id


@pytest.mark.parametrize("mode", ["empty", "no_primary", "different_roles"])
def test_intake_preserves_api_cardinality_semantics(world, subjects, mode):
    # Existing API/schema/database intentionally allow unlinked intake and distinct roles on a subject.
    data = payload(world, subjects, kind="data_product")
    if mode == "empty":
        data.subjects = []
    elif mode == "no_primary":
        data.subjects[0].role = "AFFECTED"
    else:
        data.subjects.append(data.subjects[0].model_copy(update={"role": "AFFECTED"}))
    result = create_issue(world.db, world.reporter, data)
    assert len(result.issue.subjects) == len(data.subjects)


@pytest.mark.parametrize(
    "mode",
    [
        "duplicate",
        "two_primary",
        "missing",
        "domain",
        "assignee",
        "ineligible_assignee",
        "disabled_assignee",
        "private",
    ],
)
def test_invalid_requests_create_no_records(world, subjects, mode):
    # Domain, subject, private visibility and person validation all fail before persistence.
    data = payload(world, subjects, kind="data_product")
    if mode == "duplicate":
        data.subjects *= 2
    elif mode == "two_primary":
        data.subjects.append(
            service.SubjectWrite(
                subject_type="asset", subject_id=subjects["asset"], role="PRIMARY"
            )
        )
    elif mode == "missing":
        data.subjects[0].subject_id = 2147483647
    elif mode == "domain":
        data.data_domain_id = 2147483647
    elif mode == "assignee":
        data.suggested_assignee_id = 2147483647
    elif mode == "ineligible_assignee":
        data.suggested_assignee_id = world.outsider.id
    elif mode == "disabled_assignee":
        world.owner.is_disabled = True
        world.db.commit()
        data.suggested_assignee_id = world.owner.id
    else:
        world.db.get(Glossary, subjects["glossary"]).status = "private"
        world.db.commit()
        data.subjects = [
            service.SubjectWrite(
                subject_type="glossary", subject_id=subjects["glossary"], role="PRIMARY"
            )
        ]
    before = world.db.scalar(select(func.count()).select_from(DataIssue))
    with pytest.raises(HTTPException):
        create_issue(world.db, world.reporter, data)
    assert world.db.scalar(select(func.count()).select_from(DataIssue)) == before


@pytest.mark.parametrize("caller", ["human", "agent"])
def test_assignment_is_suggestion_and_retry_is_persisted(world, subjects, caller):
    # Reusing a completed key cannot create a second issue or claim accountable ownership.
    data = payload(
        world, subjects, kind="data_product", suggested_assignee_id=world.owner.id
    )
    actor = world.reporter if caller == "human" else agent(world)
    first = create_issue(world.db, actor, data)
    second = create_issue(world.db, actor, data)
    assert first.data_issue_id == second.data_issue_id
    assert (
        second.issue.suggested_assignee_id == world.owner.id
        and second.issue.owner is None
    )
    data.title = "Materially changed concern"
    with pytest.raises(HTTPException) as conflict:
        create_issue(world.db, actor, data)
    assert conflict.value.status_code == 409


def test_transaction_failure_rolls_back_issue_subjects_and_receipt(world, subjects):
    # Failure while recording history cannot leave an issue whose retry might duplicate it.
    before = world.db.scalar(select(func.count()).select_from(DataIssue))
    before_subjects = world.db.scalar(
        select(func.count()).select_from(DataIssueSubject)
    )
    before_events = world.db.scalar(select(func.count()).select_from(DataIssueEvent))
    with (
        patch.object(
            service,
            "event_for",
            side_effect=RuntimeError("synthetic persistence fault"),
        ),
        pytest.raises(RuntimeError),
    ):
        create_issue(world.db, world.reporter, payload(world, subjects))
    assert world.db.scalar(select(func.count()).select_from(DataIssue)) == before
    assert (
        world.db.scalar(select(func.count()).select_from(DataIssueSubject))
        == before_subjects
    )
    assert (
        world.db.scalar(select(func.count()).select_from(DataIssueEvent))
        == before_events
    )


def test_agent_retry_reauthorizes_private_subjects_and_revocation(world, subjects):
    # An old completed mutation response is never a fresh grant to disclose protected metadata.
    actor = agent(world)
    data = payload(world, subjects, kind="glossary")
    first = create_issue(world.db, actor, data)
    assert create_issue(world.db, actor, data).data_issue_id == first.data_issue_id
    world.db.get(Glossary, subjects["glossary"]).status = "private"
    world.db.commit()
    with pytest.raises(HTTPException) as hidden:
        create_issue(world.db, actor, data)
    assert hidden.value.status_code == 404
    world.db.get(ExternalAgent, actor.agent_id).permissions = []
    world.db.commit()
    with pytest.raises(HTTPException) as revoked:
        create_issue(world.db, actor, data)
    assert revoked.value.status_code == 403


def test_product_routing_policy_is_shared_with_http(world, subjects):
    # An explicitly supplied conflicting Product domain is rejected by both entry points.
    other = Domain(
        name="Different routing",
        description="Not primary ownership",
        functional_owner_id=world.owner.id,
    )
    world.db.add(other)
    world.db.commit()
    data = payload(world, subjects, kind="data_product")
    data.data_domain_id = other.id
    with pytest.raises(HTTPException) as rejected:
        create_issue(world.db, world.reporter, data)
    assert rejected.value.status_code == 422
    response = world.client.post(
        "/data-issues",
        json=IssueCreate.model_validate(
            data.model_dump(exclude={"confirmed", "request_key"})
        ).model_dump(mode="json"),
    )
    assert response.status_code == 422


@pytest.mark.parametrize("kind", get_args(SubjectType))
def test_agent_rejects_guessed_or_out_of_scope_subjects(world, subjects, kind):
    # Typed IDs, including Application Domains and Contracts, never bypass per-subject scope.
    actor = agent(world)
    subjects[kind] = 2147483647
    before = world.db.scalar(select(func.count()).select_from(DataIssue))
    with pytest.raises(HTTPException) as rejected:
        create_issue(world.db, actor, payload(world, subjects, kind=kind))
    assert rejected.value.status_code == 404
    assert world.db.scalar(select(func.count()).select_from(DataIssue)) == before


def test_agent_cross_domain_and_disabled_authority_fail_closed(world, subjects):
    # An independent creator cannot use a human-visible domain or stale enabled flag.
    actor = agent(world)
    other = Domain(
        name="Outside agent scope",
        description="Protected",
        functional_owner_id=world.owner.id,
    )
    world.db.add(other)
    world.db.commit()
    data = payload(world, subjects)
    data.data_domain_id = other.id
    with pytest.raises(HTTPException) as domain:
        create_issue(world.db, actor, data)
    assert domain.value.status_code == 403
    data.data_domain_id = world.domain.id
    world.db.get(ExternalAgent, actor.agent_id).enabled = False
    world.db.commit()
    with pytest.raises(HTTPException) as disabled:
        create_issue(world.db, actor, data)
    assert disabled.value.status_code == 403


def test_agent_audit_attribution_is_not_issuer_identity(world, subjects):
    # The shared audit trail attributes writes to the independent stable principal.
    from app.audit.model import AuditRecord

    actor = agent(world)
    result = create_issue(
        world.db, actor, payload(world, subjects, kind="data_product")
    )
    receipts = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "data_issue",
                AuditRecord.object_id == str(result.data_issue_id),
            )
        )
    )
    assert receipts and all(
        row.actor_kind == "agent"
        and row.agent_id == actor.agent_id
        and row.user_id is None
        for row in receipts
    )


def test_concurrent_retries_return_one_committed_issue():
    # Separate sessions reproduce stale snapshots before the caller lock is acquired.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy.orm import Session

    from app.users.model import User

    barrier = Barrier(2)
    unique = uuid4().hex
    with Session(engine) as db:
        user = User(username=unique, password="unused", email=f"{unique}@example.test")
        db.add(user)
        db.flush()
        domain = Domain(
            name=unique,
            description="Isolated concurrent test",
            functional_owner_id=user.id,
        )
        db.add(domain)
        db.commit()
        user_id, domain_id = user.id, domain.id
    data = DataIssueCreateInput(
        title="Concurrent report",
        description="Same reviewed mutation",
        data_domain_id=domain_id,
        subjects=[
            service.SubjectWrite(
                subject_type="data_domain", subject_id=domain_id, role="PRIMARY"
            )
        ],
        request_key=uuid4(),
        confirmed=True,
    )

    def invoke():
        # An ordinary read opens a REPEATABLE READ snapshot in each transaction.
        with Session(engine) as db:
            actor = db.get(User, user_id)
            assert actor is not None
            barrier.wait(timeout=10)
            return create_issue(db, actor, data).data_issue_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(invoke) for _ in range(2)]
        identities = [future.result(timeout=30) for future in futures]
    assert len(set(identities)) == 1
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataIssue)
                .where(DataIssue.reporter_id == user_id)
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataIssueEvent)
                .where(
                    DataIssueEvent.actor_kind == "user",
                    DataIssueEvent.actor_id == user_id,
                    DataIssueEvent.event_type == "CREATED",
                )
            )
            == 1
        )


def test_retry_keys_are_caller_scoped_and_rotation_stable(world, subjects):
    # Shared input/key does not disclose another person's issue; rotating an agent credential preserves identity.
    from dataclasses import replace

    data = payload(world, subjects, kind="data_product")
    first = create_issue(world.db, world.reporter, data)
    second = create_issue(world.db, world.outsider, data)
    assert first.data_issue_id != second.data_issue_id
    actor = agent(world)
    own = create_issue(world.db, actor, data)
    assert (
        create_issue(world.db, replace(actor, credential_id=100), data).data_issue_id
        == own.data_issue_id
    )


def test_real_mcp_bearer_creation_and_allowlist(mcp_client):
    # Real transport/authentication, grants, domain scope, creation and usage audit use isolated PostgreSQL.
    from sqlalchemy.orm import Session

    from app.domains.feature_scope import DomainFeatureScope
    from app.external_agents import service as credentials
    from app.external_agents.model import AgentInvocation
    from app.external_agents.schemas import ExternalAgentTokenCreate
    from app.users.model import User
    from tests.mcp.test_mcp_contract_audit import call, call_envelope

    unique = uuid4().hex
    with Session(engine) as db:
        admin = User(
            username=unique,
            password="unused",
            email=f"{unique}@example.test",
            role="admin",
        )
        db.add(admin)
        db.flush()
        domain = Domain(
            name=unique, description="Isolated actual MCP", functional_owner_id=admin.id
        )
        db.add(domain)
        db.commit()
        token, secret = credentials.create_token(
            db,
            admin,
            ExternalAgentTokenCreate(
                name="MCP issue creator",
                description="Synthetic transport test",
                domain_id=domain.id,
                domain_role="steward",
                enabled=True,
                permissions=["data_issue_create"],
            ),
        )
        agent_id, domain_id = token.agent_id, domain.id
    data = DataIssueCreateInput(
        title="Actual MCP intake",
        description="Explicitly authorized synthetic report",
        data_domain_id=domain_id,
        subjects=[
            service.SubjectWrite(
                subject_type="data_domain", subject_id=domain_id, role="PRIMARY"
            )
        ],
        request_key=uuid4(),
        confirmed=True,
    )
    mcp_client.headers["Authorization"] = f"Bearer {secret}"
    result = call(mcp_client, "data_issue_create", data.model_dump(mode="json"))
    assert not result.get("isError"), result
    identity = result["structuredContent"]["data_issue_id"]
    assert (
        call(mcp_client, "data_issue_create", data.model_dump(mode="json"))[
            "structuredContent"
        ]["data_issue_id"]
        == identity
    )
    # Both new reports and saved creation receipts use the current domain setting.
    with Session(engine) as db:
        db.add(
            DomainFeatureScope(domain_id=domain_id, quality_remediation_enabled=False)
        )
        db.commit()
    for key in (data.request_key, uuid4()):
        denied = call_envelope(
            mcp_client,
            "data_issue_create",
            data.model_copy(update={"request_key": key}).model_dump(mode="json"),
        )
        assert denied["error"] == {
            "code": -32602,
            "message": "Tool not found or not available.",
        }
    with Session(engine) as db:
        persisted = db.get(DataIssue, identity)
        assert persisted is not None and persisted.reporter_id is None
        assert (
            db.scalar(
                select(AgentInvocation).where(
                    AgentInvocation.agent_id == agent_id,
                    AgentInvocation.tool_name == "data_issue_create",
                    AgentInvocation.outcome == "succeeded",
                )
            )
            is not None
        )
        stored_agent = db.get(ExternalAgent, agent_id)
        assert stored_agent is not None
        stored_agent.permissions = []
        db.commit()
    denied = call_envelope(
        mcp_client, "data_issue_create", data.model_dump(mode="json")
    )
    assert denied["error"] == {
        "code": -32602,
        "message": "Tool not found or not available.",
    }
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(DataIssue)
                .where(DataIssue.id == identity)
            )
            == 1
        )


def test_agent_creation_retry_cannot_read_later_human_revisions(world, subjects):
    # Retaining a creation key must not turn the mutation into an independent issue-history reader.
    from app.data_issues.schemas import StartTriageCommand

    actor = agent(world)
    data = payload(world, subjects, kind="data_product")
    created = create_issue(world.db, actor, data)
    reviewed = service.start_triage(
        world.db,
        world.steward,
        created.data_issue_id,
        StartTriageCommand(expected_version=created.issue.version),
    )
    assert reviewed.status == "TRIAGE"
    with pytest.raises(HTTPException) as denied:
        create_issue(world.db, actor, data)
    assert denied.value.status_code == 409
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataIssue)
            .where(DataIssue.id == created.data_issue_id)
        )
        == 1
    )
