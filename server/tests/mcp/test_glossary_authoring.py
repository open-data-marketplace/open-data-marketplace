"""Independent agents author ordinary catalogue meaning without publication or human impersonation."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.business_terms import service as terms
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation, ExternalAgent, ExternalAgentToken
from app.external_agents.permissions import GLOSSARY_WRITE_TOOLS
from app.glossaries.model import Glossary
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.mcp.test_asset_maintenance import problem
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, dispatch, negotiate
from tests.mcp.test_search_pool_postgresql import world as world


def invoke(client, tool_name, **values):
    # Keep the business name field separate from the MCP operation identifier.
    return dispatch(client, tool_name, {"input": values})


@pytest.fixture
def author(world, mounted_client):
    # Keep ordinary, private, Collection and foreign containers beside each other to catch scope bypasses.
    with world.sessions.begin() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = [
            "glossary_get_context",
            "business_term_get",
            *GLOSSARY_WRITE_TOOLS,
        ]
        foreign = Domain(
            name="Foreign vocabulary", description="", functional_owner_id=human.id
        )
        db.add(foreign)
        db.flush()
        containers = []
        for label, scope, private, collection in [
            ("ordinary", agent.domain_id, False, False),
            ("private", agent.domain_id, True, False),
            ("collection", agent.domain_id, False, True),
            ("foreign", foreign.id, False, False),
        ]:
            glossary = Glossary(
                name=label,
                description="Before",
                domain_id=scope,
                glossary_owner_id=human.id,
                status="private" if private else "public",
                is_collection=collection,
            )
            db.add(glossary)
            db.flush()
            containers.append(glossary.id)
        value = SimpleNamespace(
            domain=agent.domain_id,
            ordinary=containers[0],
            private=containers[1],
            collection=containers[2],
            foreign=containers[3],
        )
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    return value


def term_body(world, glossary_id) -> dict[str, object]:
    # The accountable human owner is not the author of the agent's immutable first draft.
    return dict(
        glossary_id=glossary_id,
        name="Account",
        definition="Business meaning",
        business_term_owner_id=world.human_id,
        properties=[{"name": "Source", "value": "Reviewed"}],
        confirmed=True,
    )


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_wire_create_edit_draft_and_existing_read(
    world, mounted_client, author, protocol
):
    # Both supported wire protocols use API policy, explicit grants and truthful agent authorship.
    negotiate(mounted_client, protocol)
    created = invoke(
        mounted_client,
        "glossary_create",
        name="Finance",
        description="Vocabulary",
        glossary_owner_id=world.human_id,
        confirmed=True,
    )["result"]["structuredContent"]
    assert created["domain_id"] == author.domain and created["status"] == "public"
    assert created["glossary_parent_id"] is None
    edited = invoke(
        mounted_client,
        "glossary_update",
        glossary_id=created["id"],
        name="Reviewed",
        description="Updated",
        confirmed=True,
    )["result"]["structuredContent"]
    assert (
        edited["description"] == "Updated"
        and edited["glossary_owner_id"] == world.human_id
    )
    receipt = invoke(
        mounted_client, "business_term_create_draft", **term_body(world, created["id"])
    )["result"]["structuredContent"]
    assert (
        receipt["creator_agent_id"] == world.agent_id
        and "creator_application_id" not in receipt
    )
    assert receipt["status"] == "draft" and receipt["version"] == 1
    # Existing global detail reads retain their previous contract rather than gaining authoring privileges.
    detail = invoke(mounted_client, "business_term_get", business_term_id=receipt["id"])
    assert not detail["result"].get("isError", False)
    with world.sessions() as db:
        term = db.get_one(BusinessTerm, receipt["id"])
        revision = db.get_one(BusinessTermRevision, receipt["working_revision_id"])
        assert (
            term.published_revision_id is None
            and term.working_revision_id == revision.id
        )
        assert revision.creator_agent_id == world.agent_id
        assert (
            revision.created_by_id is None and revision.creator_application_id is None
        )
        assert (
            revision.published_by_id is None
            and revision.publisher_application_id is None
        )
        assert list(
            db.execute(
                select(
                    BusinessTermRevisionProperty.name,
                    BusinessTermRevisionProperty.value,
                ).where(BusinessTermRevisionProperty.revision_id == revision.id)
            )
        ) == [("Source", "Reviewed")]
        receipts = list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name.in_(GLOSSARY_WRITE_TOOLS)
                )
            )
        )
        assert len(receipts) == 3 and all(
            row.status_code == 200 and row.agent_id == world.agent_id
            for row in receipts
        )


@pytest.mark.parametrize("container", ["private", "foreign", "collection"])
def test_scope_rejects_both_edits_and_term_creation(
    world, mounted_client, author, container
):
    # Neither a known ID nor an independent write grant bypasses public ordinary exact-domain scope.
    identifier = getattr(author, container)
    for name, body in [
        (
            "glossary_update",
            dict(
                glossary_id=identifier, name="Changed", description="", confirmed=True
            ),
        ),
        ("business_term_create_draft", term_body(world, identifier)),
    ]:
        assert (
            problem(invoke(mounted_client, name, **body))["code"]
            == "not_found_or_forbidden"
        )
    with world.sessions() as db:
        assert db.get_one(Glossary, identifier).description == "Before"
        assert not db.scalar(select(func.count()).select_from(BusinessTerm))


@pytest.mark.parametrize(
    "field,value",
    [
        ("domain_id", 1),
        ("status", "private"),
        ("is_collection", True),
        ("glossary_parent_id", 1),
        ("confirmed", False),
    ],
)
def test_narrow_creation_schema_blocks_escalation(
    world, mounted_client, author, field, value
):
    # Transport validation prevents caller-selected domain, privacy, Collection intent, hierarchy or false confirmation.
    body = dict(
        name="Finance", description="", glossary_owner_id=world.human_id, confirmed=True
    )
    body[field] = value
    assert (
        problem(invoke(mounted_client, "glossary_create", **body))["code"]
        == "invalid_input"
    )


def test_independent_grants_and_live_revocation(world, mounted_client, author):
    # An old registration receives no new capability and selecting one grant does not fill prerequisites.
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = ["glossary_get_context"]
    assert (
        invoke(
            mounted_client,
            "business_term_create_draft",
            **term_body(world, author.ordinary),
        )["error"]["code"]
        == -32602
    )
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            "business_term_create_draft"
        ]
    assert (
        problem(
            invoke(
                mounted_client,
                "business_term_create_draft",
                **term_body(world, author.ordinary),
            )
        )["code"]
        == "not_found_or_forbidden"
    )
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = ["glossary_get_context", "business_term_create_draft"]
    assert (
        invoke(
            mounted_client,
            "glossary_update",
            glossary_id=author.ordinary,
            name="Bad",
            description="",
            confirmed=True,
        )["error"]["code"]
        == -32602
    )
    with world.sessions.begin() as db:
        db.get_one(ExternalAgentToken, world.token_id).revoked_at = datetime.now(
            UTC
        ).replace(tzinfo=None)
    assert (
        problem(
            invoke(
                mounted_client,
                "business_term_create_draft",
                **term_body(world, author.ordinary),
            )
        )["code"]
        == "authentication_required"
    )


def test_contribution_pause_and_bad_owner(world, mounted_client, author):
    # The integration grant cannot override paused catalogue contributions or missing human identity.
    body = term_body(world, author.ordinary)
    body["business_term_owner_id"] = 999999
    assert problem(invoke(mounted_client, "business_term_create_draft", **body))
    with world.sessions.begin() as db:
        db.add(
            DomainFeatureScope(
                domain_id=author.domain, glossary_business_terms_enabled=False
            )
        )
    assert (
        problem(
            invoke(
                mounted_client,
                "business_term_create_draft",
                **term_body(world, author.ordinary),
            )
        )["code"]
        == "domain_contribution_disabled"
    )
    assert (
        problem(
            invoke(
                mounted_client,
                "glossary_create",
                name="Paused",
                description="",
                glossary_owner_id=world.human_id,
                confirmed=True,
            )
        )["code"]
        == "domain_contribution_disabled"
    )


def test_commit_failure_rolls_back_term_revision_and_success_receipt(
    world, mounted_client, author
):
    # A failed commit leaves no identity, immutable draft or misleading successful invocation receipt.
    def fail_commit(db):
        # Fail after the domain service has staged its revision and properties.
        if any(
            isinstance(row, BusinessTerm) and row.name == "Account"
            for row in db.identity_map.values()
        ):
            raise IntegrityError("controlled failure", {}, RuntimeError("PRIVATE"))

    event.listen(Session, "before_commit", fail_commit)
    try:
        result = invoke(
            mounted_client,
            "business_term_create_draft",
            **term_body(world, author.ordinary),
        )
        assert problem(result)["code"] == "changed"
    finally:
        event.remove(Session, "before_commit", fail_commit)
    with world.sessions() as db:
        assert not db.scalar(select(func.count()).select_from(BusinessTerm))
        assert not db.scalar(select(func.count()).select_from(BusinessTermRevision))
        assert not db.scalar(
            select(func.count())
            .select_from(AgentInvocation)
            .where(
                AgentInvocation.tool_name == "business_term_create_draft",
                AgentInvocation.status_code == 200,
            )
        )


def test_human_sessions_cannot_use_integration_policy(world, mounted_client, author):
    # Even human administrators must use their normal authoring workflow, never integration policy adapters.
    with world.sessions.begin() as db:
        db.get_one(User, world.human_id).role = "admin"
    mounted_client.headers.pop("Authorization", None)
    mounted_client.headers["Origin"] = ORIGIN
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    assert (
        problem(
            invoke(
                mounted_client,
                "business_term_create_draft",
                **term_body(world, author.ordinary),
            )
        )["code"]
        == "not_found_or_forbidden"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "published"),
        ("kind", "business_object"),
        ("parent_id", 1),
        ("created_by_id", 1),
        ("confirmed", False),
    ],
)
def test_term_creation_cannot_publish_or_change_workflow(
    world, mounted_client, author, field, value
):
    # First-draft creation cannot be upgraded into publication, another concept kind or a human-authored revision.
    body = term_body(world, author.ordinary)
    body[field] = value
    assert (
        problem(invoke(mounted_client, "business_term_create_draft", **body))["code"]
        == "invalid_input"
    )


def test_authorized_human_can_publish_agent_draft_without_reassigning_author(
    world, mounted_client, author
):
    # Agent creation hands a normal first draft to the existing human workflow, retaining both identities.
    receipt = invoke(
        mounted_client,
        "business_term_create_draft",
        **term_body(world, author.ordinary),
    )["result"]["structuredContent"]
    with world.sessions() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        db.add(
            UserDomainResponsibility(
                user_id=human.id, domain_id=author.domain, role="lead_data_steward"
            )
        )
        db.commit()
        published = terms.publish_working_revision(
            db, receipt["id"], receipt["working_revision_id"], human, 1
        )
        assert (
            published.published_revision_id == receipt["working_revision_id"]
            and published.working_revision_id is None
        )
        revision = db.get_one(BusinessTermRevision, receipt["working_revision_id"])
        assert revision.creator_agent_id == world.agent_id
        assert (
            revision.created_by_id is None and revision.creator_application_id is None
        )
        assert (
            revision.published_by_id == human.id
            and revision.publisher_application_id is None
        )
