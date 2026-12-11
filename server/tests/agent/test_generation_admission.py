"""Generation slots have bounded configuration and cancellation-safe request lifetimes."""

import asyncio
from threading import Event
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.agent import admission
from app.agent.settings import AgentSettings, agent_settings


@pytest.mark.parametrize("name", ["MAX_CONCURRENT_PER_USER", "MAX_CONCURRENT_GLOBAL"])
@pytest.mark.parametrize("value", ["0", "-1", "invalid", "1025"])
def test_invalid_capacity_settings_fail_closed(monkeypatch, name, value):
    # Invalid deployment limits cannot disable admission or accidentally create unlimited slots.
    monkeypatch.setenv("MARKETPLACE_AGENT_" + name, value)
    agent_settings.cache_clear()
    try:
        with pytest.raises(
            RuntimeError, match="Invalid Marketplace agent configuration"
        ):
            agent_settings()
    finally:
        agent_settings.cache_clear()


def test_defaults_and_environment_capacity_overrides(monkeypatch):
    # Safe defaults can be tuned independently without changing per-minute request limits.
    assert AgentSettings().max_concurrent_per_user == 2
    assert AgentSettings().max_concurrent_global == 8
    monkeypatch.setenv("MARKETPLACE_AGENT_MAX_CONCURRENT_PER_USER", "3")
    monkeypatch.setenv("MARKETPLACE_AGENT_MAX_CONCURRENT_GLOBAL", "12")
    agent_settings.cache_clear()
    try:
        settings = agent_settings()
        assert settings.max_concurrent_per_user == 3
        assert settings.max_concurrent_global == 12
    finally:
        agent_settings.cache_clear()


def test_database_failure_prevents_generation(monkeypatch):
    # Losing the shared capacity ledger must not silently bypass the production limits.
    monkeypatch.setattr(
        admission,
        "SessionLocal",
        MagicMock(
            side_effect=OperationalError("connect", {}, Exception("private detail"))
        ),
    )
    with pytest.raises(HTTPException) as error:
        admission.reserve("test-lease", 7, AgentSettings())
    assert error.value.status_code == 503
    assert "private detail" not in error.value.detail


def test_setup_time_does_not_extend_lease_deadline(monkeypatch):
    # Slow database setup cannot start a provider run after its crash-recovery slot has expired.
    monkeypatch.setattr(admission, "reserve", lambda *_: None)
    clock = [10.0]
    monkeypatch.setattr(admission, "monotonic", lambda: clock[0])
    slot = admission.GenerationAdmission()
    asyncio.run(slot.acquire(7, AgentSettings(timeout_seconds=5)))
    clock[0] = 12.0
    assert slot.remaining_seconds() == 3
    clock[0] = 15.0
    with pytest.raises(HTTPException) as error:
        slot.remaining_seconds()
    assert error.value.status_code == 503


def test_cancellation_during_reservation_drains_sql_before_release(monkeypatch):
    async def scenario():
        # A cancelled request must first finish its reservation transaction, then remove that exact lease.
        started, commit = Event(), Event()
        identifiers = []
        released = []

        def reserve(identifier, *_):
            # Hold the worker at the transaction boundary until the cancellation has arrived.
            identifiers.append(identifier)
            started.set()
            assert commit.wait(5)

        monkeypatch.setattr(admission, "reserve", reserve)
        monkeypatch.setattr(admission, "release", released.append)

        async def request():
            # Exercise the same yield dependency used around the real SSE response.
            dependency = admission.generation_admission()
            slot = await anext(dependency)
            try:
                await slot.acquire(7, AgentSettings())
            finally:
                await dependency.aclose()

        task = asyncio.create_task(request())
        try:
            assert await asyncio.to_thread(started.wait, 5)
            task.cancel()
            await asyncio.sleep(0)
            assert not released
        finally:
            commit.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert released == identifiers and len(released) == 1

    asyncio.run(scenario())


def test_synchronous_generation_releases_its_lease_after_failure(monkeypatch):
    # Failed drafts must return their shared slot just like disconnected conversational responses.
    reserved, released = [], []
    monkeypatch.setattr(
        admission,
        "reserve",
        lambda identity, principal, settings: reserved.append((identity, principal)),
    )
    monkeypatch.setattr(admission, "release", released.append)
    with pytest.raises(ValueError):
        with admission.synchronous_generation(7, AgentSettings()):
            raise ValueError("provider failure")
    assert reserved == [(released[0], 7)]


def test_synchronous_capacity_refusal_does_not_run_provider(monkeypatch):
    # Saturation must fail before any provider work starts or another request's lease is released.
    def refuse(*args):
        # Model the existing shared ledger's admission refusal.
        raise HTTPException(429, "busy")

    monkeypatch.setattr(admission, "reserve", refuse)
    release = MagicMock()
    monkeypatch.setattr(admission, "release", release)
    with pytest.raises(HTTPException):
        with admission.synchronous_generation(7, AgentSettings()):
            pytest.fail("Generation must not start")
    release.assert_not_called()
