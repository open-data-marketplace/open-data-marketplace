"""MCP authors edit exact native Term drafts and publish content without human impersonation."""

import asyncio

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.business_terms import service as terms
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.feature_scope import DomainFeatureScope
from app.external_agents.access_policy import access_facts
from app.external_agents.catalogue import reference
from app.external_agents.model import AgentInvocation, ExternalAgent
from app.external_agents.permissions import TERM_WORKSPACE_TOOLS
from app.mcp.tools import mcp
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.users.model import User
from tests.mcp.test_glossary_authoring import author as author
from tests.mcp.test_glossary_authoring import invoke, problem
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_protocol_dispatch import PROTOCOLS, negotiate
from tests.mcp.test_search_pool_postgresql import world as world


@pytest.fixture
def existing(world, author):
    # Start with human-authored meaning so publication grants never depend on owning or creating the draft.
    with world.sessions.begin() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = [*agent.permissions, *TERM_WORKSPACE_TOOLS]
        term = terms.stage_draft_term(
            db,
            BusinessTermCreate(
                glossary_id=author.ordinary,
                name="Original",
                definition="Human meaning",
                business_term_owner_id=human.id,
            ),
            human,
        )
        return term.id


def workspace(client, term_id):
    # The independently granted authoring read supplies exact revision pointers and optimistic concurrency.
    return invoke(client, "business_term_get_workspace", business_term_id=term_id)[
        "result"
    ]["structuredContent"]


def edit(client, value, **overrides):
    # Preserve complete replacement semantics, including the deliberate properties list.
    body = dict(
        business_term_id=value["id"],
        expected_row_version=value["row_version"],
        name="Reviewed",
        definition="Agent meaning",
        properties=[{"name": "Source", "value": "Reviewed"}],
        confirmed=True,
    )
    return invoke(client, "business_term_update", **{**body, **overrides})


def publish(client, value, **overrides):
    # Publication always names the reviewed workspace and its exact working revision.
    body = dict(
        business_term_id=value["id"],
        expected_row_version=value["row_version"],
        revision_id=value["working_revision_id"],
        confirmed=True,
    )
    return invoke(client, "business_term_publish", **{**body, **overrides})


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_wire_edit_publish_revise_preserves_history_and_existing_reads(
    world, mounted_client, author, existing, protocol
):
    # All negotiated legacy wire versions retain the API's published-first projection and independent audit identities.
    negotiate(mounted_client, protocol)
    initial = workspace(mounted_client, existing)
    edited = edit(mounted_client, initial)["result"]["structuredContent"]
    assert edited["status"] == "draft" and edited["published_revision_id"] is None
    assert edited["working_revision_id"] != initial["working_revision_id"]
    published = publish(mounted_client, edited)["result"]["structuredContent"]
    assert (
        published["status"] == "published" and published["working_revision_id"] is None
    )
    revised = edit(mounted_client, published, definition="Next draft")["result"][
        "structuredContent"
    ]
    assert revised["published_revision_id"] == published["revision_id"]
    detail = invoke(mounted_client, "business_term_get", business_term_id=existing)[
        "result"
    ]["structuredContent"]
    assert (
        detail["definition"] == "Agent meaning"
        and revised["definition"] == "Next draft"
    )
    with world.sessions() as db:
        original = db.get_one(BusinessTermRevision, initial["revision_id"])
        revision = db.get_one(BusinessTermRevision, published["revision_id"])
        assert (
            original.created_by_id == world.human_id
            and original.definition == "Human meaning"
        )
        assert (
            revision.creator_agent_id == world.agent_id
            and revision.publisher_agent_id == world.agent_id
        )
        assert (
            revision.created_by_id is None and revision.creator_application_id is None
        )
        assert (
            revision.published_by_id is None
            and revision.publisher_application_id is None
        )
        assert revision.published_at is not None
        term = db.get_one(BusinessTerm, existing)
        assert (
            term.business_term_owner_id == world.human_id
            and term.glossary_id == author.ordinary
        )
        receipts = list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name.in_(
                        ["business_term_update", "business_term_publish"]
                    )
                )
            )
        )
        assert len(receipts) == 3 and all(
            row.status_code == 200 and row.agent_id == world.agent_id
            for row in receipts
        )


def test_publish_only_grant_can_publish_human_draft_without_edit_permission(
    world, mounted_client, author, existing
):
    # Explicit publication authority is sufficient approval and never impersonates the original human author.
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = [
            "glossary_get_context",
            "business_term_get_workspace",
            "business_term_publish",
        ]
    value = workspace(mounted_client, existing)
    assert edit(mounted_client, value)["error"]["code"] == -32602
    result = publish(mounted_client, value)["result"]["structuredContent"]
    with world.sessions() as db:
        revision = db.get_one(BusinessTermRevision, result["revision_id"])
        assert (
            revision.created_by_id == world.human_id
            and revision.creator_agent_id is None
        )
        assert (
            revision.publisher_agent_id == world.agent_id
            and revision.published_by_id is None
        )
    assert (
        problem(
            publish(
                mounted_client, {**result, "working_revision_id": result["revision_id"]}
            )
        )["code"]
        == "changed"
    )


def test_separate_new_grants_and_prerequisites_are_default_denied(
    world, mounted_client, author, existing
):
    # Older saved grants keep global reads, without gaining workspace access, editing or publication.
    with world.sessions.begin() as db:
        agent = db.get_one(ExternalAgent, world.agent_id)
        agent.permissions = ["business_term_get", "glossary_get_context"]
    assert (
        "structuredContent"
        in invoke(mounted_client, "business_term_get", business_term_id=existing)[
            "result"
        ]
    )
    for name in TERM_WORKSPACE_TOOLS:
        assert (
            invoke(mounted_client, name, business_term_id=existing)["error"]["code"]
            == -32602
        )
    for missing in ("glossary_get_context", "business_term_get_workspace"):
        with world.sessions.begin() as db:
            db.get_one(ExternalAgent, world.agent_id).permissions = [
                name
                for name in ["glossary_get_context", *TERM_WORKSPACE_TOOLS]
                if name != missing
            ]
        assert (
            problem(
                invoke(
                    mounted_client,
                    "business_term_publish",
                    business_term_id=existing,
                    expected_row_version=1,
                    revision_id=1,
                    confirmed=True,
                )
            )["code"]
            == "not_found_or_forbidden"
        )


@pytest.mark.parametrize("tool", ["business_term_update", "business_term_publish"])
def test_stale_versions_and_wrong_revision_leave_workspace_unchanged(
    world, mounted_client, author, existing, tool
):
    # A caller cannot overwrite a concurrent human edit or publish a stale/foreign content snapshot.
    value = workspace(mounted_client, existing)
    call = edit if tool == "business_term_update" else publish
    assert (
        problem(
            call(mounted_client, value, expected_row_version=value["row_version"] + 10)
        )["code"]
        == "changed"
    )
    if tool == "business_term_publish":
        assert (
            problem(publish(mounted_client, value, revision_id=999999))["code"]
            == "changed"
        )
    assert workspace(mounted_client, existing) == value


@pytest.mark.parametrize("scope", ["private", "foreign", "collection"])
def test_workspace_and_both_writes_use_api_container_scope(
    world, mounted_client, author, existing, scope
):
    # Existing global metadata reads never authorize an ineligible authoring container.
    with world.sessions.begin() as db:
        set_audit_actor(db, db.get_one(User, world.human_id))
        db.get_one(BusinessTerm, existing).glossary_id = getattr(author, scope)
    for name, body in [
        ("business_term_get_workspace", dict(business_term_id=existing)),
        (
            "business_term_update",
            dict(
                business_term_id=existing,
                expected_row_version=1,
                name="Bad",
                definition="Bad",
                confirmed=True,
            ),
        ),
        (
            "business_term_publish",
            dict(
                business_term_id=existing,
                expected_row_version=1,
                revision_id=1,
                confirmed=True,
            ),
        ),
    ]:
        assert (
            problem(invoke(mounted_client, name, **body))["code"]
            == "not_found_or_forbidden"
        )


def test_contribution_pause_keeps_workspace_readable(
    world, mounted_client, author, existing
):
    # Paused authoring/publication cannot be overridden by a selected grant; read scope is unchanged.
    value = workspace(mounted_client, existing)
    with world.sessions.begin() as db:
        db.add(
            DomainFeatureScope(
                domain_id=author.domain, glossary_business_terms_enabled=False
            )
        )
    assert workspace(mounted_client, existing) == value
    assert (
        problem(edit(mounted_client, value))["code"] == "domain_contribution_disabled"
    )
    assert (
        problem(publish(mounted_client, value))["code"]
        == "domain_contribution_disabled"
    )


@pytest.mark.parametrize("tool", ["business_term_update", "business_term_publish"])
def test_commit_failure_rolls_back_content_and_publication_receipt(
    world, mounted_client, author, existing, tool
):
    # Final transaction failure never leaves changed pointers, partial history or a successful write receipt.
    value = workspace(mounted_client, existing)

    def fail_commit(db):
        # Fail after the domain service has staged its projection and publisher identity.
        if any(
            isinstance(row, BusinessTerm) and row.id == existing
            for row in db.identity_map.values()
        ):
            raise IntegrityError("controlled failure", {}, RuntimeError("PRIVATE"))

    event.listen(Session, "before_commit", fail_commit)
    try:
        assert (
            problem(
                (edit if tool == "business_term_update" else publish)(
                    mounted_client, value
                )
            )["code"]
            == "changed"
        )
    finally:
        event.remove(Session, "before_commit", fail_commit)
    assert workspace(mounted_client, existing) == value
    with world.sessions() as db:
        assert (
            list(
                db.scalars(
                    select(BusinessTermRevision).where(
                        BusinessTermRevision.business_term_id == existing
                    )
                )
            )[0].publisher_agent_id
            is None
        )
        assert not list(
            db.scalars(
                select(AgentInvocation).where(
                    AgentInvocation.tool_name == tool,
                    AgentInvocation.status_code == 200,
                )
            )
        )


def test_generated_access_separates_read_write_publish_and_approval():
    # Backend-generated reference and Settings use the same reviewed publication classification.
    document = reference(asyncio.run(mcp.get_tools()))
    for name, action in [
        ("business_term_get_workspace", "read"),
        ("business_term_update", "write"),
        ("business_term_publish", "publish"),
    ]:
        facts = access_facts(name)
        assert facts["action"] == action
        assert facts["required_permissions"] == list(
            dict.fromkeys([name, "glossary_get_context", "business_term_get_workspace"])
        )
        row = next(item for item in document.tools if item.name == name)
        assert row.supported_callers == ["external_agent"]
    assert access_facts("business_term_publish")["required_roles"] == []


@pytest.mark.parametrize("proposal", ["relationship", "product"])
def test_publication_never_activates_pending_proposals(
    world, mounted_client, author, existing, proposal
):
    # Publishing content cannot activate separately governed relationships or Product memberships.
    value = workspace(mounted_client, existing)
    with world.sessions.begin() as db:
        human = db.get_one(User, world.human_id)
        set_audit_actor(db, human)
        if proposal == "product":
            product = DataProduct(
                name="Candidate",
                definition="",
                type="subject-oriented",
                certification_status=False,
                update_frequency="daily",
                data_product_owner_id=human.id,
                domain_id=author.domain,
            )
            db.add(product)
            db.flush()
            link = DataProductBusinessTerm(
                data_product_id=product.id,
                business_term_id=existing,
                created_by_user_id=human.id,
                updated_by_user_id=human.id,
            )
        else:
            kind = RelationshipType(
                glossary_id=author.ordinary,
                key="related",
                label="Related",
                created_by_id=human.id,
                updated_by_id=human.id,
            )
            db.add(kind)
            db.flush()
            link = BusinessTermRelationship(
                owning_glossary_id=author.ordinary,
                subject_term_id=existing,
                object_term_id=existing,
                relationship_type_id=kind.id,
                created_by_id=human.id,
                updated_by_id=human.id,
            )
        db.add(link)
    assert problem(publish(mounted_client, value))["code"] == "changed"
    assert workspace(mounted_client, existing) == value
    with world.sessions() as db:
        assert db.get_one(BusinessTerm, existing).published_revision_id is None
        assert (
            db.get_one(BusinessTermRevision, value["revision_id"]).publisher_agent_id
            is None
        )


def test_human_mcp_session_cannot_use_integration_policy(
    world, mounted_client, author, existing
):
    # A human administrator still follows human publication checks rather than an integration grant.
    value = workspace(mounted_client, existing)
    with world.sessions.begin() as db:
        db.get_one(User, world.human_id).role = "admin"
    mounted_client.headers.pop("Authorization", None)
    mounted_client.headers["Origin"] = ORIGIN
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    for call in (
        lambda: invoke(
            mounted_client, "business_term_get_workspace", business_term_id=existing
        ),
        lambda: edit(mounted_client, value),
        lambda: publish(mounted_client, value),
    ):
        assert problem(call())["code"] == "not_found_or_forbidden"


@pytest.mark.parametrize("tool", ["business_term_update", "business_term_publish"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_row_version", None),
        ("confirmed", False),
        ("business_term_owner_id", 1),
        ("kind", "business_object"),
    ],
)
def test_write_contracts_cannot_skip_version_or_escalate_fields(
    world, mounted_client, author, existing, tool, field, value
):
    # Typed required concurrency and confirmation protect the same immutable ownership/kind boundaries as the API.
    original = workspace(mounted_client, existing)
    call = edit if tool == "business_term_update" else publish
    assert (
        problem(call(mounted_client, original, **{field: value}))["code"]
        == "invalid_input"
    )
    assert workspace(mounted_client, existing) == original
