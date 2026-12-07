"""Prove all three mappers share durable capacity across independent PostgreSQL sessions."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.glossaries.ai_mapping import service as term_mapping
from app.glossaries.ai_mapping.admission import MAX_ACTIVE_ANALYSES
from app.glossaries.ai_mapping.model import MappingAnalysis
from app.glossaries.ai_mapping.timeouts import ANALYSIS_MODELS, start_analysis
from app.glossaries.collection_mapping import service as collection_mapping
from app.glossaries.model import Glossary
from app.logical_data_models.ai_mapping import service as physical_mapping
from app.logical_data_models.model import LogicalDataModel
from app.users.model import User
from tests.glossaries.ai_mapping.test_ai_mapping_mysql import pytestmark as pytestmark
from tests.glossaries.ai_mapping.test_ai_mapping_mysql import world as world


def test_replays_and_capacity_are_shared_across_mapping_paths(world, monkeypatch):
    # Reuse a migrated catalogue with an authorized Glossary and physical Asset.
    for service in (collection_mapping, physical_mapping):
        monkeypatch.setattr(service, "agent_settings", term_mapping.agent_settings)
    with Session(world.engine, expire_on_commit=False) as db:
        glossary = db.get_one(Glossary, world.glossary_id)
        collection = Glossary(
            name="Admission test Collection",
            description="Business concepts",
            domain_id=glossary.domain_id,
            glossary_owner_id=world.actor_id,
            is_collection=True,
        )
        model = LogicalDataModel(
            name="Admission test Logical Data Model",
            code=uuid4().hex,
            data_domain_id=glossary.domain_id,
            status="published",
        )
        others = [
            User(
                username=uuid4().hex,
                email=f"{uuid4().hex}@example.test",
                password="unused",
                role="admin",
            )
            for _ in range(MAX_ACTIVE_ANALYSES)
        ]
        db.add_all([collection, model, *others])
        db.commit()
        collection_id, model_id = collection.id, model.id
        other_ids = [actor.id for actor in others]

    def submit(kind: str, actor_id: int) -> int:
        # Each submission owns a separate database transaction like an independent API worker.
        with Session(world.engine) as db:
            actor = db.get_one(User, actor_id)
            if kind == "term":
                return term_mapping.enqueue(
                    db, world.glossary_id, world.asset_ids[0], actor
                ).id
            if kind == "collection":
                return collection_mapping.enqueue(db, collection_id, model_id, actor).id
            return physical_mapping.enqueue(db, model_id, world.asset_ids[0], actor).id

    def parallel_submit(requests: list[tuple[str, int]]) -> list[int | None]:
        # Start contenders together and distinguish intentional backpressure from unexpected failures.
        barrier = Barrier(len(requests))

        def attempt(request: tuple[str, int]) -> int | None:
            barrier.wait(timeout=10)
            try:
                return submit(*request)
            except HTTPException as error:
                assert error.status_code == 429
                assert error.headers and int(error.headers["Retry-After"]) > 0
                return None

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(attempt, requests))

    first, replay = parallel_submit([("term", world.actor_id)] * 2)
    assert first is not None and replay == first
    with Session(world.engine) as db:
        # Running work continues to reserve the requester's slot.
        start_analysis(db.get_one(MappingAnalysis, first))
        db.commit()
    assert parallel_submit(
        [("collection", world.actor_id), ("physical", world.actor_id)]
    ) == [None, None]
    assert submit("term", world.actor_id) == first

    with Session(world.engine) as db:
        # Terminal work remains in history and opens capacity for the next legitimate request.
        db.get_one(MappingAnalysis, first).status = "completed"
        db.commit()
    released = parallel_submit(
        [("collection", world.actor_id), ("physical", world.actor_id)]
    )
    assert sum(result is not None for result in released) == 1
    winner = "collection" if released[0] is not None else "physical"
    assert submit(winner, world.actor_id) == next(
        result for result in released if result is not None
    )

    # Different curators contend for the same global capacity, without sharing each other's receipts.
    admitted = parallel_submit([("physical", actor_id) for actor_id in other_ids])
    assert (
        len({result for result in admitted if result is not None})
        == MAX_ACTIVE_ANALYSES - 1
    )
    with Session(world.engine) as db:
        assert (
            sum(
                db.scalar(select(func.count()).select_from(table)) or 0
                for table in ANALYSIS_MODELS
            )
            == MAX_ACTIVE_ANALYSES + 1
        )
