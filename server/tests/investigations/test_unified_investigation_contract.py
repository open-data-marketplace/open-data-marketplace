"""Offline contracts for the common assistant and operator cleanup."""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.agent import service as agent_service
from app.agent import tools
from app.agent.schemas import ChatConversation, ChatTurn
from app.investigations import cleanup, service
from app.investigations.contracts import InvestigationContext, InvestigationView
from app.main import app
from app.semantic_index.retrieval.schemas import RetrievalContext


def test_capability_groups_are_registered_once_and_maturity_tools_require_grant(
    monkeypatch,
):
    """The coordinator sees existing tools once and omits protected reads after revocation."""
    registered = {tool.name for tool in tools.tool_registry()}
    grouped = [name for _, names in tools.CAPABILITY_GROUPS.values() for name in names]
    assert set(grouped) == registered
    assert len(grouped) == len(set(grouped))
    db = MagicMock()
    db.get.return_value = SimpleNamespace(id=7, is_disabled=False)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(tools, "SessionLocal", lambda: manager)
    monkeypatch.setattr(
        tools.maturity_service,
        "authorize_evaluation",
        lambda _actor: (_ for _ in ()).throw(HTTPException(403, "Revoked")),
    )
    principal = cast(RetrievalContext, SimpleNamespace(principal_id=7))
    available = {tool.name for tool in tools.available_tools(principal)}
    assert "data_management_search" in available
    assert not available.intersection(tools.MATURITY_READ_TOOLS)


def test_maturity_adoption_is_not_an_agent_operation():
    assert (
        "/agent/conversations/{conversation_id}/adopt-maturity"
        not in app.openapi()["paths"]
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/conversations/00000000-0000-0000-0000-000000000001/adopt-maturity"
        )
    assert response.status_code == 404


def test_record_selection_requires_a_current_checked_page(monkeypatch):
    """A browser cannot choose an arbitrary Product ID as the investigation referent."""
    payload = {
        "metric_id": "data_product.registered_reuse_pct",
        "requested_domain_ids": [10],
        "resolved_domain_ids": [10],
        "include_enterprise_shared": False,
        "include_unassigned": False,
        "total": 1,
        "offset": 0,
        "limit": 5,
        "records": [{"entity_id": 42, "name": "Customer Product"}],
        "has_more": False,
        "evaluated_at": "2026-10-29T10:00:00Z",
    }
    monkeypatch.setattr(
        service,
        "evidence",
        lambda *_: SimpleNamespace(
            source_capability="shared_metric_records", payload={"block": payload}
        ),
    )
    monkeypatch.setattr(
        service,
        "read_context",
        lambda *_: InvestigationView(context=InvestigationContext(), revision=3),
    )
    selected = []
    monkeypatch.setattr(service, "select_entity", lambda *args: selected.append(args))
    with pytest.raises(HTTPException) as caught:
        service.select_from_evidence("conversation", 7, "evidence", 99)
    assert caught.value.status_code == 404
    result = service.select_from_evidence("conversation", 7, "evidence", 42)
    assert result.entity_type == "data_product" and result.entity_id == 42
    assert selected[0][3] == 3


def test_restored_metric_turn_is_redacted_after_grant_revocation(monkeypatch):
    """A saved chat answer cannot bypass current evidence authorization on reload."""
    turn = ChatTurn(
        id="message",
        prompt="Product reuse",
        answer="Data Product reuse %: 7 of 12 eligible entities; 58.3%.",
        status="completed",
        sources=[],
        evidence_refs=["receipt"],
        degraded=False,
        created_at=datetime(2026, 10, 29),
    )
    conversation = ChatConversation(
        id="conversation",
        title="Product reuse",
        created_at=turn.created_at,
        updated_at=turn.created_at,
        turns=[turn],
    )

    async def revoked(*_args):
        raise HTTPException(403, "Revoked")

    async def immediate(call):
        return call()

    monkeypatch.setattr(agent_service.orchestration, "authorized_receipt", revoked)
    monkeypatch.setattr(agent_service, "offload", immediate)
    monkeypatch.setattr(agent_service, "load_sources", lambda *_: [])
    state = cast(
        tools.AgentContext,
        SimpleNamespace(principal=SimpleNamespace(principal_id=7)),
    )
    restored = asyncio.run(agent_service.authorized_history(conversation, state))
    assert "58.3" not in restored.turns[0].answer
    assert restored.turns[0].sources == []


def test_cleanup_is_bounded_and_idempotent_without_a_scheduler(monkeypatch):
    """Operators can repeat small child-first purges without touching live rows."""
    with pytest.raises(ValueError):
        cleanup.purge_expired(0)
    db = MagicMock()
    db.scalars.return_value = []
    manager = MagicMock()
    manager.__enter__.return_value = db
    db.begin.return_value.__enter__.return_value = db
    monkeypatch.setattr(cleanup, "SessionLocal", lambda: manager)
    assert cleanup.purge_expired(5) == {
        "evidence": 0,
        "finding_sets": 0,
        "investigations": 0,
    }
    db.execute.assert_not_called()


def test_followup_retains_registered_reuse_definition_without_old_chat_prose():
    """The selected metric's rule remains available when an owner asks why a Product qualifies."""
    from app.agent.settings import AgentSettings

    state = tools.AgentContext(
        RetrievalContext(principal_id=7),
        "conversation",
        "support-reference",
        MagicMock(),
        AgentSettings(),
    )
    state.investigation.selected_metric_id = "data_product.registered_reuse_pct"
    message = ChatTurn(
        id="turn",
        prompt="Why does this Product qualify?",
        answer="",
        status="running",
        sources=[],
        degraded=False,
        created_at=datetime(2026, 10, 29),
    )
    conversation = ChatConversation(
        id="conversation",
        title="Reuse investigation",
        created_at=message.created_at,
        updated_at=message.created_at,
    )
    envelope = str(agent_service.model_history(conversation, message, state))
    assert "at least two distinct active Use Cases" in envelope
    assert "DataProductUseCase" in envelope


@pytest.mark.parametrize(
    "claim", ["1 of 1 eligible published Products", "Reuse is 100.0%"]
)
def test_followup_cannot_deliver_a_metric_quantity_without_measurement(claim: str):
    """A remembered Product cannot become an invented aggregate after reload or scope filtering."""
    from app.agent.settings import AgentSettings

    state = tools.AgentContext(
        RetrievalContext(principal_id=7),
        "conversation",
        "support-reference",
        MagicMock(),
        AgentSettings(),
    )
    state.investigation.selected_metric_id = "data_product.registered_reuse_pct"
    with pytest.raises(ValueError, match="Unchecked metric quantity"):
        agent_service.validate_answer(claim, state)
