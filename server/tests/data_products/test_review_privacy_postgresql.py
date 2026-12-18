"""Product review evidence follows Glossary privacy before generation and after publication."""

import json
from datetime import datetime
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import event, select

from app.agent.settings import AgentSettings
from app.business_terms import service as terms
from app.business_terms.schemas import BusinessTermCreate
from app.data_products import review, review_evidence, review_read, service
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.data_products.review_model import DataProductReview
from app.data_products.schemas import DataProductCreate
from tests.business_terms.test_business_term_creation_mysql import CreationWorld
from tests.business_terms.test_business_term_creation_mysql import (
    world as creation_world,
)

world = creation_world


def product(world: CreationWorld, *, suffix: str = "") -> DataProduct:
    # Use the normal Product intake without automatically queuing a review for an Ideation draft.
    return service.create_data_product(
        DataProductCreate(
            name=world.name + suffix,
            definition="Product purpose",
            type="subject-oriented",
            update_frequency="daily",
            status="ideation",
            certification_status=False,
            domain_id=world.glossary.domain_id,
            data_product_owner_id=world.actor.id,
        ),
        world.db,
        world.actor,
    )


def queued_review(world: CreationWorld, item: DataProduct) -> DataProductReview:
    # Each privacy scenario submits one revision. Never edit another Product's review.
    return world.db.scalars(
        select(DataProductReview).where(DataProductReview.data_product_id == item.id)
    ).one()


def test_private_glossary_evidence_is_never_captured(world: CreationWorld):
    # Linking a private Term to a broadly readable Product cannot widen the Term's disclosure boundary.
    item = product(world)
    term = terms.create_term(
        world.db,
        BusinessTermCreate(
            glossary_id=world.glossary.id,
            name="Restricted terminology",
            definition="Private business meaning",
            status="published",
            business_term_owner_id=world.actor.id,
        ),
        world.actor,
    )
    world.db.add(
        DataProductBusinessTerm(
            data_product_id=item.id,
            business_term_id=term.id,
            state="published",
            created_by_user_id=world.actor.id,
            updated_by_user_id=world.actor.id,
        )
    )
    world.db.flush()
    public = review_evidence.capture_evidence(item, world.db, world.actor)
    assert "Private business meaning" in json.dumps(public)
    # A machine publisher is additionally restricted to its own Domain even for public evidence.
    from app.authorization.principal import ApplicationPrincipal

    foreign_machine = ApplicationPrincipal(
        1, 1, "Scoped publisher", world.glossary.domain_id + 1000000, frozenset()
    )
    assert "Private business meaning" not in json.dumps(
        review_evidence.capture_evidence(item, world.db, foreign_machine)
    )
    world.glossary.status = "private"
    world.db.flush()
    private = review_evidence.capture_evidence(item, world.db, world.actor)
    assert "Private business meaning" not in json.dumps(private)
    assert private["public_glossary_ids"] == []
    assert not review_evidence.review_glossaries_public(
        world.db, public["public_glossary_ids"]
    )


def test_legacy_review_narratives_are_withheld():
    # Previously generated private text cannot escape through retained history after the evidence policy changes.
    job = DataProductReview(
        id=1,
        rubric_version="1",
        results=[
            {
                "dimension": "business_context",
                "score": 7,
                "motivation": "Private meaning",
                "provisional": False,
            }
        ],
        product_revision=datetime(2026, 1, 1),
        product_status="design",
        status="completed",
        average_score=7,
    )
    result = review_read.summarize_history(job)
    assert result.scores == {}
    assert "Private meaning" not in result.model_dump_json()


def test_review_queue_admission_refuses_excess_work(world: CreationWorld, monkeypatch):
    # Queue quotas apply inside the publication transaction, independently of provider availability.
    monkeypatch.setattr(
        review,
        "agent_settings",
        lambda: AgentSettings(max_queued_reviews_per_principal=1),
    )
    item = product(world)
    item.status = "design"
    review.enqueue_review(item, world.db, world.actor)
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        review.admit_review(world.db, world.actor.id)
    assert error.value.status_code == 429
    assert queued_review(world, item).status == "queued"


def test_review_worker_never_sends_evidence_after_glossary_becomes_private(
    world: CreationWorld, monkeypatch
):
    # A queued snapshot must recheck privacy immediately before provider admission.
    from contextlib import contextmanager

    item = product(world)
    item.status = "design"
    review.enqueue_review(item, world.db, world.actor)
    job = queued_review(world, item)
    job.evidence = {**job.evidence, "public_glossary_ids": [world.glossary.id]}
    world.glossary.status = "private"
    world.db.flush()

    @contextmanager
    def session():
        # Reuse the fixture transaction while retaining the real worker's SQL selection path.
        yield world.db

    class Sessions:
        # The worker opens one business transaction for its claimed review dimension.
        begin = staticmethod(session)

    monkeypatch.setattr(review, "SessionLocal", Sessions)
    monkeypatch.setattr(
        review, "agent_settings", lambda: AgentSettings(api_key=SecretStr("test"))
    )
    provider = Mock()
    monkeypatch.setattr(review, "generation_provider", provider)
    assert review.process_next_review()
    assert job.status == "failed" and job.error_code == "private_evidence"
    provider.assert_not_called()


@pytest.mark.parametrize("other_product_first", [False, True])
def test_saved_review_narratives_recheck_current_glossary_privacy(
    world: CreationWorld, other_product_first: bool
):
    # Reproduce an earlier publication's queued review without depending on test order.
    earlier = None
    if other_product_first:
        other = product(world, suffix="-other")
        other.status = "design"
        review.enqueue_review(other, world.db, world.actor)
        earlier = queued_review(world, other)

    # Narratives derived while a Glossary was public must disappear when that Glossary becomes private.
    item = product(world)
    item.status = "design"
    review.enqueue_review(item, world.db, world.actor)
    job = queued_review(world, item)
    job.evidence = {**job.evidence, "public_glossary_ids": [world.glossary.id]}
    job.status = "completed"
    job.results = [
        {
            "dimension": "business_context",
            "score": 7,
            "motivation": "Restricted meaning",
            "confidence": "high",
            "provisional": False,
            "criteria": [],
            "evidence_gaps": [],
            "suggested_improvements": [],
        }
    ]
    world.db.flush()
    visible = review_read.read_reviews(
        world.db,
        item,
        offset=0,
        limit=10,
        review_id=job.id,
        summary_only=False,
        actor=world.actor,
    )
    assert "Restricted meaning" in visible.model_dump_json()
    world.glossary.status = "private"
    world.db.flush()
    hidden = review_read.read_reviews(
        world.db,
        item,
        offset=0,
        limit=10,
        review_id=job.id,
        summary_only=False,
        actor=world.actor,
    )
    assert hidden.dimensions == [] and hidden.history[0].scores == {}
    assert "Restricted meaning" not in hidden.model_dump_json()
    if earlier is not None:
        # Saving and redacting this narrative must leave the other review untouched.
        world.db.refresh(earlier)
        assert earlier.status == "queued" and earlier.results == []


def test_history_privacy_queries_are_bounded_across_a_page(world: CreationWorld):
    # Reviewing more submission history must not perform one authorization query per saved narrative.
    item = product(world)
    for number in range(12):
        world.db.add(
            DataProductReview(
                data_product_id=item.id,
                submitted_by_user_id=world.actor.id,
                product_revision=datetime(2026, 1, number + 1),
                product_status="design",
                rubric_version=review.RUBRIC_VERSION,
                status="completed",
                evidence={"public_glossary_ids": [world.glossary.id]},
                results=[],
                average_score=7,
            )
        )
    world.db.flush()
    selects = []
    connection = world.db.connection()

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        # Count actual database reads, including privacy decisions, without relying on elapsed time.
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(connection, "before_cursor_execute", observe)
    try:
        page = review_read.read_reviews(
            world.db,
            item,
            offset=0,
            limit=12,
            review_id=None,
            summary_only=False,
            actor=world.actor,
        )
    finally:
        event.remove(connection, "before_cursor_execute", observe)
    assert len(page.history) == 12
    assert len(selects) <= 6
