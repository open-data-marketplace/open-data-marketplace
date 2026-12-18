"""All three mapping workers must honor the same durable transaction boundaries."""

from datetime import timedelta
from unittest.mock import Mock

import httpx2 as httpx
import pytest
from openai import APIError
from sqlalchemy.orm import Session

from app.glossaries.ai_mapping import jobs, lifecycle, service, timeouts
from app.glossaries.ai_mapping.model import MappingAnalysis
from app.glossaries.collection_mapping import jobs as collection_jobs
from app.glossaries.collection_mapping import service as collection_service
from app.glossaries.collection_mapping.model import CollectionMappingAnalysis
from app.logical_data_models.ai_mapping import jobs as physical_jobs
from app.logical_data_models.ai_mapping import service as physical_service
from app.logical_data_models.ai_mapping.model import PhysicalMappingAnalysis
from app.users.model import User
from tests.glossaries.ai_mapping import test_ai_mapping_mysql as terms
from tests.glossaries.collection_mapping import (
    test_collection_mapping_mysql as collections,
)
from tests.logical_data_models.ai_mapping import test_physical_mapping_mysql as physical

# Register each catalogue fixture separately so only the selected mapper owns the queue.
pytestmark = terms.pytestmark
term_world = terms.world
collection_world = collections.world
physical_world = physical.world


@pytest.fixture(params=["term_world", "collection_world", "physical_world"])
def analysis(request, mysql_catalogue):
    # Enqueue through each domain's normal permission checks in its migrated catalogue.
    world = request.getfixturevalue(request.param)
    engine, _ = mysql_catalogue
    if request.param == "term_world":
        with Session(engine) as db:
            actor = db.get_one(User, world.actor_id)
            queued = service.enqueue(db, world.glossary_id, world.asset_ids[0], actor)
        return (
            engine,
            jobs,
            MappingAnalysis,
            queued.id,
            service.remove,
            world.glossary_id,
        )
    if request.param == "collection_world":
        queued = collection_service.enqueue(
            world.db, world.glossary.id, world.model.id, world.actor
        )
        return (
            engine,
            collection_jobs,
            CollectionMappingAnalysis,
            queued.id,
            collection_service.remove,
            world.glossary.id,
        )
    queued = physical_service.enqueue(
        world.db, world.model.id, world.assets[0].id, world.actor
    )
    return (
        engine,
        physical_jobs,
        PhysicalMappingAnalysis,
        queued.id,
        physical_service.remove,
        world.model.id,
    )


@pytest.mark.parametrize(
    "outcome", ["success", "provider_error", "cleared", "revoked", "timeout"]
)
def test_mapping_worker_transactions(analysis, monkeypatch, outcome):
    # Two requests allow the second response to arrive after committed progress.
    engine, worker, model, identity, remove, scope = analysis
    batches = worker.batches
    monkeypatch.setattr(worker, "batches", lambda *args: batches(*args)[:1] * 2)
    provider = Mock()
    monkeypatch.setattr(worker, "generation_provider", lambda _: provider)
    now = timeouts.utc_now()
    monkeypatch.setattr(timeouts, "utc_now", lambda: now)
    with Session(engine, expire_on_commit=False) as db:
        row = db.get_one(model, identity)

        def generate(**kwargs):
            nonlocal now
            # A separate reviewer can observe, clear or revoke while generation is in flight.
            assert not db.in_transaction()
            with Session(engine) as other:
                current = other.get_one(model, identity)
                assert current.status == "running"
                actor = other.get_one(User, current.requester_id)
                if outcome == "cleared":
                    remove(other, scope, identity, actor)
                elif outcome == "revoked":
                    actor.is_disabled = True
                    other.commit()
                elif outcome == "provider_error":
                    raise APIError(
                        "unavailable",
                        request=httpx.Request("POST", "https://example.test"),
                        body=None,
                    )
                elif outcome == "timeout" and current.completed_batches == 1:
                    now += timedelta(seconds=timeouts.EXECUTION_SECONDS)
            return {"suggestions": []}

        provider.generate_structured_with_timeout.side_effect = generate
        worker.run_analysis(db, row, lambda: False)
        assert not db.in_transaction()

    # Always inspect durable state from a fresh identity map.
    with Session(engine) as observer:
        saved = observer.get(model, identity)
        calls = provider.generate_structured_with_timeout.call_count
        if outcome == "cleared":
            assert saved is None and calls == 1
            return
        assert saved is not None and saved.completed_at is not None
        assert saved.total_batches == 2
        expected = {
            "success": ("completed", None, 2, 0, 2),
            "provider_error": ("failed", "provider_error", 0, 2, 2),
            "revoked": ("failed", "authorization_changed", 0, 0, 1),
            "timeout": ("incomplete", "execution_timeout", 1, 0, 2),
        }
        assert (
            saved.status,
            saved.failure_code,
            saved.completed_batches,
            saved.failed_batches,
            calls,
        ) == expected[outcome]


def test_late_progress_rolls_back_only_the_uncommitted_batch(analysis, monkeypatch):
    # Validation can exhaust the execution budget after the worker acquired its row lock.
    engine, _, model, identity, _, _ = analysis
    now = timeouts.utc_now()
    monkeypatch.setattr(timeouts, "utc_now", lambda: now)
    with Session(engine, expire_on_commit=False) as db:
        row = db.get_one(model, identity)
        assert lifecycle.lock_analysis(db, row)
        assert db.in_transaction()
        timeouts.start_analysis(row)
        row.total_batches = 2
        row.completed_batches = 1
        assert lifecycle.commit_progress(db, row)
        assert not db.in_transaction()

        # Even flushed progress must be discarded before recording the timeout.
        assert lifecycle.lock_analysis(db, row)
        row.completed_batches += 1
        db.flush()
        now += timedelta(seconds=timeouts.EXECUTION_SECONDS)
        assert not lifecycle.commit_progress(db, row)
        assert not db.in_transaction()

        # A late retry cannot replace a durable timeout with success.
        lifecycle.finish_analysis(db, row)
        assert not db.in_transaction()
    with Session(engine) as observer:
        saved = observer.get_one(model, identity)
        assert saved.completed_batches == 1
        assert saved.status == "incomplete"
        assert saved.failure_code == "execution_timeout"
