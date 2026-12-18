"""Every mapper has separate, non-renewable queue and execution budgets."""

import asyncio
import time
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr

from app.agent.providers import AzureOpenAIAdapter, OpenAIAdapter
from app.agent.settings import AgentSettings
from app.glossaries.ai_mapping import jobs, lifecycle, timeouts
from app.glossaries.ai_mapping.model import MappingAnalysis
from app.glossaries.ai_mapping.schemas import CandidateBatch
from app.glossaries.collection_mapping import jobs as collection_jobs
from app.glossaries.collection_mapping.model import CollectionMappingAnalysis
from app.logical_data_models.ai_mapping import jobs as physical_jobs
from app.logical_data_models.ai_mapping.model import PhysicalMappingAnalysis
from app.users.model import User

MODELS = [MappingAnalysis, CollectionMappingAnalysis, PhysicalMappingAnalysis]


@pytest.fixture(autouse=True)
def checked_generation_scope(monkeypatch):
    # Fake-session worker tests isolate provider and clock behavior; PostgreSQL worker tests exercise live contribution scopes.
    for module in (jobs, collection_jobs, physical_jobs):
        monkeypatch.setattr(module, "require_generation", lambda *args: None)


@pytest.mark.parametrize(
    "module,model",
    [
        (jobs, MappingAnalysis),
        (collection_jobs, CollectionMappingAnalysis),
        (physical_jobs, PhysicalMappingAnalysis),
    ],
)
@pytest.mark.parametrize("completed", [0, 1])
def test_execution_deadline_finishes_each_mapper_and_keeps_partial_progress(
    monkeypatch, module, model, completed
):
    row = model(
        id=1,
        status="running",
        started_at=timeouts.utc_now(),
        requester_id=1,
        model_identifier="test",
        provider="openai",
        completed_batches=completed,
        failed_batches=0,
    )
    db = MagicMock()
    db.get.return_value = User(id=1, is_disabled=False)
    monkeypatch.setattr(module, "build_context", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(module, "batches", lambda *_args: [([], [], "context")])
    monkeypatch.setattr(
        module, "agent_settings", lambda: AgentSettings(api_key=SecretStr("test"))
    )
    provider = MagicMock()
    provider.generate_structured_with_timeout.side_effect = TimeoutError
    monkeypatch.setattr(module, "generation_provider", lambda _settings: provider)
    module.run_analysis(db, row, lambda: False)
    assert row.failure_code == "execution_timeout"
    assert row.status == ("incomplete" if completed else "failed")
    assert row.completed_batches == completed
    assert row.completed_at is not None
    assert (
        0
        < provider.generate_structured_with_timeout.call_args.kwargs["timeout_seconds"]
        <= 20
    )


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    "status,age,expired,code",
    [
        ("queued", 59.999, False, None),
        ("queued", 60, True, "queue_timeout"),
        ("running", 19.999, False, None),
        ("running", 20, True, "execution_timeout"),
    ],
)
def test_exact_deadlines_for_all_mappers(model, status, age, expired, code):
    now = timeouts.utc_now()
    row = model(
        status=status,
        created_at=now - timedelta(seconds=age if status == "queued" else 600),
        started_at=now - timedelta(seconds=age) if status == "running" else None,
        updated_at=now,
        completed_batches=0,
    )
    assert timeouts.expire_if_due(row, now) is expired
    assert row.failure_code == code
    assert row.status == ("failed" if expired else status)
    assert row.completed_at == (now if expired else None)


@pytest.mark.parametrize("model", MODELS)
def test_execution_expiry_retains_progress_and_is_terminal(model):
    now = timeouts.utc_now()
    row = model(
        status="running",
        started_at=now - timedelta(seconds=20),
        completed_batches=2,
        failed_batches=1,
        total_batches=5,
    )
    assert timeouts.expire_if_due(row, now)
    assert row.status == "incomplete"
    assert row.failure_code == "execution_timeout"
    assert row.completed_batches == 2
    assert row.failed_batches == 1
    assert row.total_batches == 5
    assert not timeouts.expire_if_due(row, now + timedelta(days=1))
    assert row.completed_at == now


@pytest.mark.parametrize("model", MODELS)
def test_claim_starts_separate_execution_budget_without_renewal(model, monkeypatch):
    now = timeouts.utc_now()
    monkeypatch.setattr(timeouts, "utc_now", lambda: now)
    row = model(status="queued", created_at=now - timedelta(seconds=59))
    timeouts.start_analysis(row)
    assert row.started_at == now
    assert timeouts.remaining_execution_seconds(row) == 20
    monkeypatch.setattr(timeouts, "utc_now", lambda: now + timedelta(seconds=7))
    timeouts.start_analysis(row)
    assert row.started_at == now
    assert timeouts.remaining_execution_seconds(row) == 13


@pytest.mark.parametrize("model", MODELS)
def test_expired_status_read_does_not_need_a_worker(model, monkeypatch):
    row = model(
        id=1,
        status="queued",
        created_at=timeouts.utc_now() - timedelta(seconds=61),
        completed_batches=0,
    )
    db = MagicMock()
    db.scalar.return_value = row
    audit = MagicMock()
    monkeypatch.setattr(timeouts, "set_audit_actor", audit)
    actor = User(id=1)
    timeouts.expire_on_access(db, row, actor, lock=True)
    assert row.status == "failed"
    assert row.failure_code == "queue_timeout"
    audit.assert_called_once_with(db, actor)
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(row, with_for_update=True)


def test_status_read_rechecks_completion_under_lock(monkeypatch):
    row = MappingAnalysis(
        id=1,
        status="running",
        started_at=timeouts.utc_now() - timedelta(seconds=20),
        completed_batches=1,
    )
    db = MagicMock()

    def completed_before_lock(*_args):
        row.status = "completed"
        return row

    db.scalar.side_effect = completed_before_lock
    timeouts.expire_on_access(db, row, User(id=1))
    assert row.status == "completed"
    assert row.failure_code is None
    db.commit.assert_not_called()


def test_worker_discards_a_late_result_without_overwriting_timeout():
    row = MappingAnalysis(
        id=1,
        status="failed",
        failure_code="execution_timeout",
        completed_batches=0,
    )
    db = MagicMock()
    assert not lifecycle.lock_analysis(db, row)
    assert row.failure_code == "execution_timeout"
    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_slow_validation_rolls_back_uncommitted_proposals(monkeypatch):
    row = MappingAnalysis(
        id=1,
        status="running",
        started_at=timeouts.utc_now() - timedelta(seconds=20),
        completed_batches=1,
    )
    db = MagicMock()
    finish = MagicMock()
    monkeypatch.setattr(lifecycle, "finish_analysis", finish)
    assert not lifecycle.commit_progress(db, row)
    db.rollback.assert_called_once()
    db.commit.assert_not_called()
    finish.assert_called_once_with(db, row, "execution_timeout")


@pytest.mark.parametrize("adapter_type", [OpenAIAdapter, AzureOpenAIAdapter])
def test_provider_deadline_cancels_the_operation_including_retry_waits(
    monkeypatch, adapter_type
):
    # A short real timer proves cancellation instead of merely checking configured HTTP timeouts.
    adapter = adapter_type(AgentSettings(api_key=SecretStr("test-only")))
    cancelled = False

    async def stalled(**_kwargs):
        nonlocal cancelled
        try:
            await asyncio.sleep(10)
        finally:
            cancelled = True

    monkeypatch.setattr(adapter, "_generate_structured_async", stalled)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        adapter.generate_structured_with_timeout(
            timeout_seconds=0.03,
            instructions="test",
            input="test",
            text_format=CandidateBatch,
            max_output_tokens=10,
        )
    assert cancelled
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("adapter_type", [OpenAIAdapter, AzureOpenAIAdapter])
def test_bounded_provider_uses_the_matching_async_protocol(monkeypatch, adapter_type):
    adapter = adapter_type(AgentSettings(api_key=SecretStr("test-only")))
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    parsed = CandidateBatch(suggestions=[])
    response = MagicMock(
        status="completed",
        output_parsed=parsed,
        choices=[MagicMock(finish_reason="stop", message=MagicMock(parsed=parsed))],
    )
    client.responses.parse = AsyncMock(return_value=response)
    client.chat.completions.parse = AsyncMock(return_value=response)
    monkeypatch.setattr(adapter, "async_client", lambda: client)
    assert (
        adapter.generate_structured_with_timeout(
            timeout_seconds=20,
            instructions="metadata",
            input="context",
            text_format=CandidateBatch,
            max_output_tokens=8000,
        )
        == parsed
    )
    if adapter_type is AzureOpenAIAdapter:
        client.chat.completions.parse.assert_awaited_once()
        client.responses.parse.assert_not_awaited()
    else:
        client.responses.parse.assert_awaited_once()
        client.chat.completions.parse.assert_not_awaited()
    client.__aexit__.assert_awaited_once()
