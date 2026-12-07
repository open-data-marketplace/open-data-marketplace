"""Offline issue provenance, SDK disclosure, and historical replay security contracts."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.agent import conversations, service, tools
from app.agent.model import AgentMessage
from app.agent.schemas import ChatConversation, IssueSourceProvenance
from app.data_issues import service as issue_service
from app.data_issues.schemas import IssueDetail
from app.investigations import service as investigations
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.users.model import User
from tests.agent.test_agent import message, setup_run, state
from tests.agent.test_agent import source as product_source
from tests.agent_fakes import ScriptedModel


def issue() -> IssueDetail:
    """Validate a synthetic, authorized lifecycle read against the real issue contract."""
    return IssueDetail.model_validate(
        {
            **{
                name: None
                for name, field in IssueDetail.model_fields.items()
                if field.is_required()
            },
            "id": 23,
            "reference": "DI-SYNTHETIC",
            "title": "Sensitive quality investigation",
            "description": "Synthetic authorized issue detail",
            "category": "QUALITY",
            "status": "IN_PROGRESS",
            "severity": "critical",
            "priority": "high",
            "data_domain": {"id": 2, "name": "Finance"},
            "created_at": investigations.now(),
            "updated_at": investigations.now(),
            "blocked": False,
            "overdue": False,
            "version": 1,
            "allowed_actions": ["plan"],
            "subjects": [],
            "origin": "MANUAL",
        }
    )


@pytest.fixture
def issue_world(monkeypatch):
    """Fake persistence only; receipt dispatch, snapshot validation and SDK tools remain real."""
    current = issue()
    row = SimpleNamespace(
        id="11111111-1111-4111-8111-111111111111",
        source_capability="data_issue",
        payload={"kind": "data_issue", "block": investigations.issue_snapshot(current)},
        observed_at=investigations.now(),
        expires_at=investigations.expiry(),
    )
    actor = User(id=7, role="user", is_disabled=False)
    db = MagicMock()
    db.get.return_value = actor
    db.scalar.return_value = row
    manager = MagicMock()
    manager.__enter__.return_value = db
    world = SimpleNamespace(current=current, row=row, actor=actor, db=db, denial=None)

    def read(db, actor, identity):
        # A changed read policy must affect tools, receipt replay and source refresh alike.
        assert actor.id == 7 and identity == 23
        if world.denial is not None:
            raise world.denial
        return world.current

    world.read = MagicMock(side_effect=read)
    monkeypatch.setattr(tools.issue_service, "read_issue", world.read)
    monkeypatch.setattr(tools, "SessionLocal", lambda: manager)
    monkeypatch.setattr(investigations, "SessionLocal", lambda: manager)
    monkeypatch.setattr(
        tools, "repository", lambda: SimpleNamespace(actor=lambda *_: actor)
    )
    monkeypatch.setattr(investigations, "_general_conversation_owned", lambda *_: None)
    maturity = MagicMock(
        side_effect=AssertionError("Issue access must not use maturity permission")
    )
    monkeypatch.setattr(
        investigations.maturity_service, "authorize_evaluation", maturity
    )

    def capture(kind, conversation, owner, capability, block):
        # Capture the actual checked payload without minting any historical identities.
        assert kind == "general" and owner == 7 and capability == "data_issue"
        row.payload = {"kind": capability, "block": block}
        return row.id

    world.capture = MagicMock(side_effect=capture)
    monkeypatch.setattr(investigations, "capture_checked_block", world.capture)
    return world


def saved_source(world):
    """Attach a receipt reference to the same compact card used in production."""
    return tools.issue_source(world.current).model_copy(
        update={
            "provenance": IssueSourceProvenance(
                evidence_id=world.row.id,
                observed_at=world.row.observed_at,
                expires_at=world.row.expires_at,
                resource_version=world.current.version,
                updated_at=world.current.updated_at,
            )
        }
    )


def run_issue(monkeypatch, world, model, *, mixed=False, prompt="Show Data Issue 23"):
    """Exercise real sequential SDK execution and finalization with isolated storage."""
    context = state()
    turn = message().model_copy(update={"prompt": prompt})
    writes = setup_run(monkeypatch, context, turn)
    if mixed:
        context.sources["data_product:42"] = product_source()

    def load(identities, principal):
        # Catalogue fixtures coexist with the real issue-specific source refresh.
        return [
            item
            for kind, identity in identities
            for item in (
                [product_source(identity)]
                if kind == "data_product"
                else tools.load_sources([(kind, identity)], principal)
            )
        ]

    monkeypatch.setattr(service, "load_sources", load)

    async def consume():
        return [event async for event in service.stream_message(context, turn, model)]

    return context, writes, asyncio.run(consume())


def test_authorized_issue_only_answer_has_durable_citation(monkeypatch, issue_world):
    """An ordinary non-maturity user can cite a checked issue and persist its receipt."""
    model = ScriptedModel(
        [
            ("get_data_issue", {"issue_id": 23}),
            ("answer", "The issue is IN_PROGRESS [data_issue:23]."),
        ]
    )
    context, writes, events = run_issue(monkeypatch, issue_world, model)
    assert events[-1].type == "message_completed" and not events[-1].partial
    assert writes[-1].sources[0].entity_type == "data_issue"
    assert writes[-1].sources[0].provenance is not None
    assert writes[-1].sources[0].provenance.evidence_id == issue_world.row.id
    assert writes[-1].evidence_refs == [issue_world.row.id]
    assert "data_issue:23" in str(model.inputs[-1])
    assert context.sources["data_issue:23"].domain is not None
    assert context.sources["data_issue:23"].domain.id == 2
    assert issue_world.read.call_count >= 5
    assert issue_world.capture.call_count == 1
    assert issue_world.row.payload["block"]["allowed_actions"] == []


@pytest.mark.parametrize(
    "change", ["revoked", "private_subject", "status", "expiry", "unavailable"]
)
def test_issue_change_before_delivery_never_discloses_buffered_answer(
    monkeypatch, issue_world, change
):
    """Revocation, hidden links, changed facts and unavailable evidence all fail closed."""

    class ChangedModel(ScriptedModel):
        async def stream_response(self, *args, **kwargs):
            # Change the policy or resource after retrieval, before final provider prose.
            if len(self.inputs) == 1:
                if change in {"revoked", "private_subject"}:
                    issue_world.denial = HTTPException(404, "Data Issue not found")
                elif change == "unavailable":
                    issue_world.denial = RuntimeError("sensitive backend diagnostic")
                elif change == "expiry":
                    issue_world.row.expires_at = investigations.now() - timedelta(
                        seconds=1
                    )
                else:
                    issue_world.current = issue_world.current.model_copy(
                        update={"status": "CLOSED", "version": 2}
                    )
            async for event in super().stream_response(*args, **kwargs):
                yield event

    prose = "The issue is IN_PROGRESS [data_issue:23]."
    _, writes, events = run_issue(
        monkeypatch,
        issue_world,
        ChangedModel(
            [
                ("get_data_issue", {"issue_id": 23}),
                ("answer", prose),
            ]
        ),
    )
    assert events[-1].type == "message_failed"
    assert not any(event.type == "answer_delta" for event in events)
    assert writes[-1].answer == "" and writes[-1].sources == []
    assert all(
        prose not in event.text and "sensitive backend" not in event.text
        for event in events
    )


@pytest.mark.parametrize("revoked", [False, True])
def test_mixed_product_issue_answers_preserve_only_authorized_content(
    monkeypatch, issue_world, revoked
):
    """An independent Product survives issue revocation without retaining the rejected narrative."""

    class MixedModel(ScriptedModel):
        async def stream_response(self, *args, **kwargs):
            if revoked and len(self.inputs) == 1:
                issue_world.denial = HTTPException(404, "Data Issue not found")
            async for event in super().stream_response(*args, **kwargs):
                yield event

    prose = "Customer 360 [data_product:42] has an ongoing issue [data_issue:23]."
    _, writes, events = run_issue(
        monkeypatch,
        issue_world,
        MixedModel(
            [
                ("get_data_issue", {"issue_id": 23}),
                ("answer", prose),
            ]
        ),
        mixed=True,
    )
    assert events[-1].type == "message_completed"
    if revoked:
        assert writes[-1].status == "partial"
        assert [source.entity_type for source in writes[-1].sources] == ["data_product"]
        assert issue_world.row.id not in writes[-1].evidence_refs
        assert (
            prose not in writes[-1].answer
            and "Sensitive quality" not in writes[-1].answer
        )
    else:
        assert writes[-1].status == "completed"
        assert {source.entity_type for source in writes[-1].sources} == {
            "data_product",
            "data_issue",
        }


def test_guessed_issue_id_is_rejected_before_lookup(monkeypatch, issue_world):
    """A model cannot invent an issue identity even when the account could read that issue."""
    _, writes, events = run_issue(
        monkeypatch,
        issue_world,
        ScriptedModel(
            [
                ("get_data_issue", {"issue_id": 23}),
                ("answer", "This issue is CLOSED."),
            ]
        ),
        prompt="Investigate data concerns",
    )
    assert events[-1].type == "message_failed"
    assert writes[-1].answer == ""
    issue_world.read.assert_not_called()
    issue_world.capture.assert_not_called()


@pytest.mark.parametrize("change", [None, "revoked", "status", "expiry", "unavailable"])
def test_issue_history_and_receipt_replay_reauthorize(monkeypatch, issue_world, change):
    """Saved issue prose and cards are never exempt from fresh resource checks."""
    source = saved_source(issue_world)
    old = message().model_copy(
        update={
            "status": "completed",
            "answer": "Sensitive quality investigation is ongoing [data_issue:23].",
            "sources": [source, product_source()],
            "evidence_refs": [issue_world.row.id],
        }
    )
    if change == "revoked":
        issue_world.denial = HTTPException(404, "Data Issue not found")
    elif change == "status":
        issue_world.current = issue_world.current.model_copy(
            update={"status": "CLOSED", "version": 2}
        )
    elif change == "expiry":
        issue_world.row.expires_at = investigations.now() - timedelta(seconds=1)
    elif change == "unavailable":
        issue_world.denial = RuntimeError("private diagnostic")
    context = state()
    conversation = ChatConversation(
        id=context.conversation_id,
        title="History",
        created_at=old.created_at,
        updated_at=old.created_at,
        turns=[old],
    )
    monkeypatch.setattr(
        service,
        "load_sources",
        lambda ids, principal: [
            product_source(identity)
            if kind == "data_product"
            else tools.issue_source(issue_world.current)
            for kind, identity in ids
        ],
    )
    restored = asyncio.run(service.authorized_history(conversation, context)).turns[0]
    if change is None:
        assert (
            restored.answer == old.answer
            and restored.sources[0].provenance == source.provenance
        )
    else:
        assert "Sensitive quality investigation" not in restored.answer
        assert [source.entity_type for source in restored.sources] == ["data_product"]
        assert restored.evidence_refs == []
        issue_world.capture.assert_not_called()


@pytest.mark.parametrize("with_product", [False, True])
def test_legacy_unproven_issue_claims_are_not_backfilled(
    monkeypatch, issue_world, with_product
):
    """Even a Product-cited legacy narrative cannot establish missing issue provenance."""
    raw_sources = (
        [
            product_source().model_dump(
                mode="json", exclude={"evidence_contract_version", "provenance"}
            )
        ]
        if with_product
        else []
    )
    row = AgentMessage(
        id="old",
        request_id="old",
        prompt="What happened?",
        answer="Restricted issue lifecycle is CLOSED.",
        status="completed",
        sources=raw_sources,
        evidence_refs=[],
        degraded=False,
        created_at=investigations.now(),
    )
    old = conversations.message_view(row)
    assert not old.sources or old.sources[0].evidence_contract_version is None
    context = state()
    conversation = ChatConversation(
        id=context.conversation_id,
        title="History",
        created_at=old.created_at,
        updated_at=old.created_at,
        turns=[old],
    )
    monkeypatch.setattr(
        service,
        "load_sources",
        lambda ids, _principal: [product_source(identity) for _kind, identity in ids],
    )
    restored = asyncio.run(service.authorized_history(conversation, context))
    assert "Restricted issue lifecycle" not in restored.turns[0].answer
    assert len(restored.turns[0].sources) == int(with_product)
    assert restored.turns[0].evidence_refs == []
    assert "Restricted issue lifecycle" not in str(
        service.model_history(restored, message(), context)
    )
    issue_world.capture.assert_not_called()


def test_issue_receipt_cannot_be_substituted_for_another_source(issue_world):
    """An owned receipt is still bound to its exact issue, card and resource version."""
    source = saved_source(issue_world)
    for changed in (
        source.model_copy(update={"entity_id": 24}),
        source.model_copy(update={"status": "CLOSED"}),
        source.model_copy(update={"provenance": None}),
    ):
        with pytest.raises(ValueError):
            tools.reauthorize_issue_source(changed, "conversation", 7)


def test_issue_claim_cannot_use_only_a_product_citation(issue_world):
    """A valid Product citation never substitutes for independently checked issue evidence."""
    context = state()
    context.sources = {
        "data_issue:23": saved_source(issue_world),
        "data_product:42": product_source(),
    }
    with pytest.raises(ValueError):
        service.validate_answer("The issue is CLOSED [data_product:42].", context)


@pytest.mark.parametrize("denied_read", [1, 2, 3])
def test_issue_access_is_checked_after_retrieval_before_publication(
    monkeypatch, issue_world, denied_read, caplog
):
    """A denial at initial retrieval, pre-capture or receipt replay never publishes issue context."""
    allowed = issue_world.read.side_effect
    calls = 0

    def read(*args):
        nonlocal calls
        calls += 1
        if calls >= denied_read:
            raise HTTPException(404, "private-issue-23-diagnostic")
        return allowed(*args)

    issue_world.read.side_effect = read
    _, writes, events = run_issue(
        monkeypatch,
        issue_world,
        ScriptedModel(
            [
                ("get_data_issue", {"issue_id": 23}),
                ("answer", "The issue is CLOSED."),
            ]
        ),
    )
    assert writes[-1].answer == "" and writes[-1].sources == []
    assert events[-1].type == "message_failed"
    assert "private-issue-23-diagnostic" not in caplog.text
    assert all("private-issue-23-diagnostic" not in event.text for event in events)
    if denied_read < 3:
        issue_world.capture.assert_not_called()


def test_issue_source_uses_issue_policy_across_catalogue_domain_filters(issue_world):
    """Root catalogue scope neither grants nor removes separately checked issue visibility."""
    principal = RetrievalContext(principal_id=7, authorized_domain_ids=frozenset({1}))
    sources = tools.load_sources([("data_issue", 23)], principal)
    assert sources[0].domain is not None
    assert sources[0].domain.id == 2
    issue_world.denial = HTTPException(404, "Data Issue not found")
    assert tools.load_sources([("data_issue", 23)], principal) == []


def test_issue_policy_query_checks_participants_and_private_subjects(monkeypatch):
    """Compile the actual policy boundary; SQL assertions do not claim live MySQL success."""
    from sqlalchemy.dialects import postgresql

    db = MagicMock()
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as denial:
        issue_service.checked_issue(db, User(id=7, role="user", is_disabled=False), 23)
    assert (
        denial.value.status_code == 404
        and denial.value.detail == "Data Issue not found"
    )
    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    for condition in (
        "reporter_id",
        "owner_id",
        "assigned_to_id",
        "user_domain_responsibility",
        "glossary_id",
        "business_term_id",
    ):
        assert condition in sql
    assert "application_domain_responsibility" not in sql
    db.reset_mock()
    with pytest.raises(HTTPException) as disabled:
        issue_service.checked_issue(db, User(id=7, role="admin", is_disabled=True), 23)
    assert disabled.value.status_code == 403
    db.scalar.assert_not_called()
