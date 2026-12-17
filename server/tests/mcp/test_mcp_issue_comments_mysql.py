"""Persist human/agent authors and shared thread permissions on isolated migrated MySQL."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.authorization.principal import AgentPrincipal
from app.comments import service
from app.comments.models import Comment
from app.comments.schemas import CommentCreate, CommentResponse
from app.core.database.session import engine
from app.data_issues import service as issues
from app.data_issues.schemas import IssueCreate, SubjectWrite
from app.external_agents.model import ExternalAgent
from app.mcp.tools.data_issue_add_comment import (
    DataIssueAddCommentInput,
    add_issue_comment,
)
from app.users.model import User
from tests.data_issues.test_data_issue_api_mysql import world as world
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated migrated MySQL ending in _test",
)


@pytest.fixture
def discussion(world):
    # The existing governed issue fixture remains the target for human and independent comments.
    world.reporter.firstname, world.reporter.lastname, world.reporter.display_name = (
        "Alex",
        "Morgan",
        "Legacy display alias",
    )
    world.db.commit()
    issue = issues.report_issue(
        world.db,
        world.reporter,
        IssueCreate(
            title="Customer identifiers",
            description="Investigated missing values",
            data_domain_id=world.domain.id,
            subjects=[
                SubjectWrite(
                    subject_type="data_product",
                    subject_id=world.product.id,
                    role="PRIMARY",
                )
            ],
        ),
    )
    row = ExternalAgent(
        name="Data Quality Agent",
        description="Independent updates",
        domain_id=world.domain.id,
        domain_role="steward",
        enabled=True,
        permissions=["data_issue_add_comment"],
    )
    world.db.add(row)
    world.db.commit()
    actor = AgentPrincipal(
        row.id, 1, row.name, world.domain.id, "steward", frozenset(row.permissions)
    )
    return issue, actor


def post(
    world,
    discussion,
    actor=None,
    *,
    body="Investigation confirmed missing identifiers.",
    parent_id=None,
    request_key=None,
):
    # Intent is explicit and identity remains separate from the typed mutation parameters.
    issue, _agent = discussion
    return add_issue_comment(
        world.db,
        actor or world.reporter,
        DataIssueAddCommentInput(
            data_issue_id=issue.id,
            body=body,
            parent_id=parent_id,
            confirmed=True,
            request_key=request_key or uuid4(),
        ),
    ).comment


@pytest.mark.parametrize("kind", ["user", "agent"])
def test_actual_author_and_projection(world, discussion, kind):
    # No synthetic User is created, and name/ID reflect the authenticated principal only.
    before = world.db.scalar(select(func.count()).select_from(User))
    _issue, actor = discussion
    result = post(world, discussion, actor if kind == "agent" else world.reporter)
    saved = world.db.get(Comment, result.id)
    assert saved is not None and result.author is not None
    assert result.author.type == kind
    assert saved.author_id == (world.reporter.id if kind == "user" else None)
    assert saved.author_agent_id == (actor.agent_id if kind == "agent" else None)
    assert result.author.display_name == (
        "Alex Morgan" if kind == "user" else "Data Quality Agent"
    )
    assert result.created_at.tzinfo is not None and result.entity_type == "data_issue"
    assert world.db.scalar(select(func.count()).select_from(User)) == before
    page = service.list_comments(
        world.db, world.reporter, "data_issue", discussion[0].id, None, 0, 10
    )
    assert [row.id for row in page.items] == [result.id]
    assert page.items[0].author == result.author
    # The existing User-authenticated HTTP endpoint exposes both principals through the same schema.
    response = world.client.get(f"/comments/{result.id}")
    assert response.status_code == 200
    assert response.json()["author"] == result.author.model_dump()
    assert response.json()["author_id"] == saved.author_id
    assert response.json()["author_agent_id"] == saved.author_agent_id


@pytest.mark.parametrize(
    "parent_kind,reply_kind",
    [("user", "user"), ("user", "agent"), ("agent", "user"), ("agent", "agent")],
)
def test_all_thread_author_combinations(world, discussion, parent_kind, reply_kind):
    # Thread ownership belongs to each comment's principal and never propagates from its parent.
    agent = discussion[1]
    parent = post(
        world, discussion, agent if parent_kind == "agent" else world.reporter
    )
    reply = post(
        world,
        discussion,
        agent if reply_kind == "agent" else world.reporter,
        parent_id=parent.id,
    )
    assert (
        reply.parent_id == parent.id
        and reply.author
        and reply.author.type == reply_kind
    )
    fresh = service.read_comment(world.db, world.reporter, parent.id)
    assert fresh.author and fresh.author.type == parent_kind and fresh.reply_count == 1
    children = service.list_comments(
        world.db, world.reporter, "data_issue", discussion[0].id, parent.id, 0, 10
    )
    assert children.items[0].id == reply.id


def test_user_edit_and_agent_moderation_rules(world, discussion):
    # An issuing/configuring human never becomes the author of an independent comment.
    human = post(world, discussion)
    edited = service.update_comment(
        world.db,
        world.reporter,
        human.id,
        "Reviewed remediation is planned.",
        human.row_version,
    )
    assert edited.author == human.author and edited.edited
    automatic = post(world, discussion, discussion[1])
    assert automatic.can_edit is False
    with pytest.raises(HTTPException) as forbidden:
        service.update_comment(
            world.db,
            world.reporter,
            automatic.id,
            "Impersonated",
            automatic.row_version,
        )
    assert forbidden.value.status_code == 403
    deleted = service.delete_comment(
        world.db, world.steward, automatic.id, None, automatic.row_version
    )
    assert deleted.body is None and deleted.author == automatic.author


def test_disabled_agent_history_remains_visible(world, discussion):
    # Revocation changes future execution, not the accountable author of old statements.
    result = post(world, discussion, discussion[1])
    record = world.db.get(ExternalAgent, discussion[1].agent_id)
    assert record is not None
    record.enabled = False
    world.db.commit()
    assert (
        service.read_comment(world.db, world.reporter, result.id).author
        == result.author
    )
    with pytest.raises(HTTPException):
        post(world, discussion, discussion[1])
    with pytest.raises(DBAPIError):
        with world.db.begin_nested():
            world.db.delete(record)
            world.db.flush()


@pytest.mark.parametrize(
    "author,agent", [(None, None), ("human", "agent"), (None, "missing")]
)
def test_database_author_exclusivity_and_agent_fk(world, discussion, author, agent):
    # Raw SQL verifies actual MySQL constraints independently of ORM/service validation.
    with pytest.raises(DBAPIError):
        with world.db.begin_nested():
            world.db.connection().execute(
                text(
                    "INSERT INTO comments(entity_type,entity_id,author_id,author_agent_id,body) VALUES ('data_issue',:issue,:human,:agent,'Constraint fixture')"
                ),
                {
                    "issue": discussion[0].id,
                    "human": world.reporter.id if author else None,
                    "agent": discussion[1].agent_id
                    if agent == "agent"
                    else 2147483647
                    if agent
                    else None,
                },
            )


def test_retry_key_is_stable_and_rejects_changed_input(world, discussion):
    # Identical text under distinct keys is legitimate; identical keys never create duplicates.
    key = uuid4()
    first = post(world, discussion, request_key=key)
    assert post(world, discussion, request_key=key).id == first.id
    with pytest.raises(HTTPException) as changed:
        post(world, discussion, body="Changed request", request_key=key)
    assert changed.value.status_code == 409
    assert post(world, discussion).id != first.id


def test_parent_cross_issue_missing_and_deleted_are_rejected(world, discussion):
    # Existing parent validation is shared by UI, MCP and both principal types.
    other = issues.report_issue(
        world.db,
        world.reporter,
        IssueCreate(
            title="Another issue",
            description="Independent thread",
            data_domain_id=world.domain.id,
        ),
    )
    foreign = service.create_comment(
        world.db,
        world.reporter,
        "data_issue",
        other.id,
        CommentCreate(body="Different issue"),
    )
    for parent in [2147483647, foreign.id]:
        with pytest.raises(HTTPException) as denied:
            post(world, discussion, discussion[1], parent_id=parent)
        assert denied.value.status_code == 404
    own = post(world, discussion)
    service.delete_comment(world.db, world.steward, own.id, None, own.row_version)
    with pytest.raises(HTTPException) as deleted:
        post(world, discussion, discussion[1], parent_id=own.id)
    assert deleted.value.status_code == 409


def test_issue_access_and_grants_are_independent(world, discussion):
    # A granted tool does not authorize a hidden issue or use its issuer's personal visibility.
    from dataclasses import replace

    with pytest.raises(HTTPException):
        post(world, discussion, world.outsider)
    for actor in [
        replace(discussion[1], domain_id=world.domain.id + 10000),
        replace(discussion[1], permissions=frozenset()),
        replace(discussion[1], domain_role="reader"),
    ]:
        with pytest.raises(HTTPException):
            post(world, discussion, actor)
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(Comment)
            .where(
                Comment.entity_type == "data_issue",
                Comment.entity_id == discussion[0].id,
            )
        )
        == 0
    )


def test_failed_persistence_rolls_back_comment_and_audit(
    world, discussion, monkeypatch
):
    # Shared audit/commit failures cannot leave a posted comment after an error response.
    before = world.db.scalar(select(func.count()).select_from(Comment))
    monkeypatch.setattr(
        world.db,
        "commit",
        lambda: (_ for _ in ()).throw(RuntimeError("synthetic audit failure")),
    )
    with pytest.raises(RuntimeError):
        post(world, discussion)
    assert world.db.scalar(select(func.count()).select_from(Comment)) == before


@pytest.fixture
def persisted_issue():
    # Committed synthetic records allow independent SDK/MCP sessions and concurrency on a dedicated test DB.
    from sqlalchemy.orm import Session

    from app.domains.model import Domain

    unique = uuid4().hex
    with Session(engine) as db:
        actor = User(
            username=unique,
            password="unused",
            email=f"{unique}@example.test",
            firstname="Alex",
            lastname="Morgan",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=unique,
            description="Isolated comment acceptance",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.commit()
        issue = issues.report_issue(
            db,
            actor,
            IssueCreate(
                title="Customer identifier issue",
                description="Reviewed synthetic issue",
                data_domain_id=domain.id,
            ),
        )
        row = ExternalAgent(
            name="Data Quality Agent",
            description="Comment acceptance",
            domain_id=domain.id,
            domain_role="steward",
            enabled=True,
            permissions=["data_issue_add_comment"],
        )
        db.add(row)
        db.commit()
        return actor.id, issue.id, row.id


@pytest.mark.parametrize(
    "intent",
    ["exact_post", "altered_reply", "read_only"],
)
def test_native_sdk_cannot_post_or_retry_comment(persisted_issue, intent):
    # Even a Data Issue administrator cannot post through a model-supplied tool call.
    import asyncio
    from unittest.mock import AsyncMock

    from agents import ModelBehaviorError, RunConfig, Runner
    from sqlalchemy.orm import Session

    from app.agent.prompts import SYSTEM_INSTRUCTIONS
    from app.agent.settings import AgentSettings
    from app.agent.tools import AgentContext, available_tools
    from app.investigations import orchestration
    from app.semantic_index.retrieval.schemas import RetrievalContext
    from tests.agent_fakes import ScriptedModel

    owner_id, issue_id, _agent_id = persisted_issue
    with Session(engine) as db:
        actor = db.get(User, owner_id)
        assert actor is not None
        parent = service.create_comment(
            db, actor, "data_issue", issue_id, CommentCreate(body="Existing thread")
        )

    state = AgentContext(
        RetrievalContext(principal_id=owner_id, is_administrator=True),
        str(uuid4()),
        "comment-native-test",
        AsyncMock(),
        AgentSettings(),
    )
    state.request_id = str(uuid4())
    state.question = (
        f"Summarize issue {issue_id}."
        if intent == "read_only"
        else f"Post a top-level comment on issue {issue_id}: Remediation is planned."
    )
    arguments: dict[str, object] = {
        "input": {
            "data_issue_id": issue_id,
            "body": "Remediation is planned."
            if intent == "exact_post"
            else "Altered text",
            "parent_id": None if intent == "exact_post" else parent.id,
            "confirmed": True,
        }
    }

    async def run():
        # Simulate fresh provider responses to a retried request using the production registry.
        for _attempt in range(2):
            model = ScriptedModel([("data_issue_add_comment", arguments)])
            tools = available_tools(state.principal)
            assert "get_data_issue" in {tool.name for tool in tools}
            agent = orchestration.coordinator(
                context_type=AgentContext,
                name="Marketplace AI",
                instructions=SYSTEM_INSTRUCTIONS,
                model=model,
                tools=tools,
                settings=state.settings,
            )
            result = Runner.run_streamed(
                agent,
                input=state.question,
                context=state,
                max_turns=5,
                run_config=RunConfig(tracing_disabled=True),
            )
            with pytest.raises(
                ModelBehaviorError, match="data_issue_add_comment not found"
            ):
                async for _event in result.stream_events():
                    pass
            assert len(model.inputs) == 1

    asyncio.run(run())
    assert state.new_evidence_refs == []
    with Session(engine) as db:
        rows = db.execute(
            select(Comment.id, Comment.body, Comment.parent_id).where(
                Comment.entity_type == "data_issue", Comment.entity_id == issue_id
            )
        ).all()
        assert rows == [(parent.id, "Existing thread", None)]


def test_historical_native_comment_receipt_invalidates_after_edit(persisted_issue):
    # Historical chat receipts still recheck the comment even though posting from chat is disabled.
    from sqlalchemy.orm import Session

    from app.agent import conversations
    from app.investigations import service as investigations

    owner_id, issue_id, _agent_id = persisted_issue
    conversation = conversations.create(owner_id)
    investigations.load_or_create("general", conversation.id, owner_id)
    with Session(engine) as db:
        actor = db.get(User, owner_id)
        assert actor is not None
        issue = issues.read_issue(db, actor, issue_id)
        comment = service.create_comment(
            db,
            actor,
            "data_issue",
            issue_id,
            CommentCreate(body="Remediation is planned."),
        )
        evidence_id = investigations.capture_issue(
            conversation.id, owner_id, issue, comment
        )
        receipt = investigations.evidence(
            "general", conversation.id, evidence_id, owner_id
        )
        saved = CommentResponse.model_validate(receipt.payload["comment"])
        assert saved.id == comment.id
        assert saved.body == comment.body
        service.update_comment(
            db, actor, comment.id, "Changed after delivery", comment.row_version
        )
    with pytest.raises(HTTPException):
        investigations.evidence("general", conversation.id, evidence_id, owner_id)


def test_concurrent_retry_posts_one_comment(persisted_issue):
    # Separate MySQL sessions start old snapshots before competing for the same stable caller lock.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy.orm import Session

    owner_id, issue_id, _agent_id = persisted_issue
    barrier = Barrier(2)
    key = uuid4()

    def submit():
        with Session(engine) as db:
            actor = db.get(User, owner_id)
            assert actor is not None
            barrier.wait(timeout=10)
            return service.create_comment(
                db,
                actor,
                "data_issue",
                issue_id,
                CommentCreate(body="Concurrent reviewed update"),
                request_key=key,
            ).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(submit) for _ in range(2)]
        ids = [task.result(timeout=30) for task in tasks]
    assert len(set(ids)) == 1
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Comment)
                .where(
                    Comment.entity_type == "data_issue", Comment.entity_id == issue_id
                )
            )
            == 1
        )


def test_real_external_mcp_authorship_and_revocation(persisted_issue, mcp_client):
    # Real bearer authentication creates an agent-authored row and an independent invocation audit.
    from sqlalchemy.orm import Session

    from app.data_issues.model import DataIssue
    from app.domains.feature_scope import DomainFeatureScope
    from app.external_agents import service as credentials
    from app.external_agents.model import AgentInvocation
    from app.external_agents.schemas import ExternalAgentTokenCreate
    from tests.mcp.test_mcp_contract_audit import call, call_envelope, response_body

    owner_id, issue_id, _unused_agent_id = persisted_issue
    with Session(engine) as db:
        actor = db.get(User, owner_id)
        issue = db.get(DataIssue, issue_id)
        assert actor is not None and issue is not None
        token, secret = credentials.create_token(
            db,
            actor,
            ExternalAgentTokenCreate(
                name="Data Quality Agent",
                description="Synthetic comment transport",
                domain_id=issue.data_domain_id,
                domain_role="steward",
                enabled=True,
                permissions=["data_issue_add_comment"],
            ),
        )
        agent_id, domain_id = token.agent_id, issue.data_domain_id
    mcp_client.headers["Authorization"] = f"Bearer {secret}"
    data = DataIssueAddCommentInput(
        data_issue_id=issue_id,
        body="The latest synthetic check still fails.",
        confirmed=True,
        request_key=uuid4(),
    ).model_dump(mode="json")
    result = call(mcp_client, "data_issue_add_comment", data)
    assert not result.get("isError"), result
    comment = result["structuredContent"]["comment"]
    assert comment["author"] == {
        "type": "agent",
        "id": agent_id,
        "display_name": "Data Quality Agent",
    }
    assert comment["author_id"] is None and comment["author_agent_id"] == agent_id
    assert (
        call(mcp_client, "data_issue_add_comment", data)["structuredContent"][
            "comment"
        ]["id"]
        == comment["id"]
    )
    # Switching off quality hides granted tools and rejects cached callers and saved retries.
    with Session(engine) as db:
        db.add(
            DomainFeatureScope(domain_id=domain_id, quality_remediation_enabled=False)
        )
        db.commit()
    advertised = response_body(
        mcp_client.post("/", json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    )["result"]["tools"]
    assert "data_issue_add_comment" not in {tool["name"] for tool in advertised}
    for key in (data["request_key"], str(uuid4())):
        denied = call_envelope(
            mcp_client, "data_issue_add_comment", {**data, "request_key": key}
        )
        assert denied["error"] == {
            "code": -32602,
            "message": "Tool not found or not available.",
        }
    with Session(engine) as db:
        configuration = db.get(DomainFeatureScope, domain_id)
        assert configuration is not None
        configuration.quality_remediation_enabled = True
        db.commit()
    assert not call(mcp_client, "data_issue_add_comment", data).get("isError")
    with Session(engine) as db:
        stored = db.get(ExternalAgent, agent_id)
        assert stored is not None
        stored.permissions = []
        db.commit()
    denied = call_envelope(mcp_client, "data_issue_add_comment", data)
    assert denied["error"] == {
        "code": -32602,
        "message": "Tool not found or not available.",
    }
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Comment)
                .where(
                    Comment.entity_type == "data_issue", Comment.entity_id == issue_id
                )
            )
            == 1
        )
        assert (
            db.scalar(
                select(AgentInvocation).where(
                    AgentInvocation.agent_id == agent_id,
                    AgentInvocation.tool_name == "data_issue_add_comment",
                    AgentInvocation.status_code == 403,
                )
            )
            is not None
        )


def test_nonexistent_issue_and_private_subject_fail_closed(world, discussion):
    # The mutation cannot reveal an inaccessible private subject through a granted issue-comment tool.
    from app.glossaries.model import Glossary

    with pytest.raises(HTTPException) as missing:
        add_issue_comment(
            world.db,
            world.reporter,
            DataIssueAddCommentInput(
                data_issue_id=2147483647,
                body="No such issue",
                confirmed=True,
                request_key=uuid4(),
            ),
        )
    assert missing.value.status_code == 404
    glossary = Glossary(
        name="Private meaning",
        description="Protected subject",
        domain_id=world.domain.id,
        glossary_owner_id=world.owner.id,
        status="private",
    )
    world.db.add(glossary)
    world.db.commit()
    private = issues.report_issue(
        world.db,
        world.owner,
        IssueCreate(
            title="Protected issue",
            description="Private meaning review",
            data_domain_id=world.domain.id,
            subjects=[
                SubjectWrite(
                    subject_type="glossary", subject_id=glossary.id, role="PRIMARY"
                )
            ],
        ),
    )
    with pytest.raises(HTTPException) as hidden:
        add_issue_comment(
            world.db,
            discussion[1],
            DataIssueAddCommentInput(
                data_issue_id=private.id,
                body="Must not post",
                confirmed=True,
                request_key=uuid4(),
            ),
        )
    assert hidden.value.status_code == 404
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(Comment)
            .where(Comment.entity_type == "data_issue", Comment.entity_id == private.id)
        )
        == 0
    )
