"""Logical roots reuse persisted Explorer evidence and authorization."""

import pytest
from fastapi import HTTPException
from sqlalchemy import event

from app.business_terms.explorer import read_explorer, read_logical_explorer
from app.business_terms.models.term import BusinessTerm
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    LogicalAttribute,
)
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

mapped = explorer_tests.mapped
world = persistence.world
pytestmark = persistence.pytestmark


@pytest.mark.parametrize("attribute_root", [False, True])
def test_logical_root_preserves_downstream_evidence(mapped, attribute_root):
    # Changing the starting subject preserves exact Product versions and explicit membership paths.
    world, obj, attr, model, entity, attribute, *_ = mapped
    business = read_explorer(
        world.db, world.requester, attr.id if attribute_root else obj.id
    )
    graph = read_logical_explorer(
        world.db,
        world.requester,
        model.id,
        entity_id=None if attribute_root else entity.id,
        attribute_id=attribute.id if attribute_root else None,
    )
    assert graph.root_id == (
        f"logical_attribute:{attribute.id}"
        if attribute_root
        else f"logical_entity:{entity.id}"
    )
    assert graph.counts == business.counts
    assert {node.id for node in graph.nodes} == {node.id for node in business.nodes}
    assert {(e.source, e.target, e.relationship) for e in graph.edges} == {
        (e.source, e.target, e.relationship) for e in business.edges
    }


@pytest.mark.parametrize("hidden", ["model", "entity", "attribute", "wrong_model"])
def test_hidden_or_wrong_model_roots_are_opaque(mapped, hidden):
    # Inaccessible ancestors cannot reveal any mappings, context or downstream assets.
    world, _, _, model, entity, attribute, *_ = mapped
    if hidden != "wrong_model":
        {"model": model, "entity": entity, "attribute": attribute}[
            hidden
        ].status = "draft"
        world.db.flush()
    with pytest.raises(HTTPException) as failure:
        read_logical_explorer(
            world.db,
            world.requester,
            model.id + 999 if hidden == "wrong_model" else model.id,
            attribute_id=attribute.id,
        )
    assert failure.value.status_code == 404
    assert failure.value.detail == "Logical concept not found"


def test_ambiguous_root_is_rejected(mapped):
    # Callers choose one subject rather than getting a silently substituted root.
    world, _, _, model, entity, attribute, *_ = mapped
    for args in ({}, {"entity_id": entity.id, "attribute_id": attribute.id}):
        with pytest.raises(HTTPException) as failure:
            read_logical_explorer(world.db, world.requester, model.id, **args)
        assert failure.value.status_code == 422


def test_private_business_concept_is_not_disclosed(mapped):
    # A public logical root stays useful while private Business representations remain hidden.
    world, _, attr, model, _, attribute, *_ = mapped
    private = Glossary(
        name="Private representation",
        description="",
        status="private",
        domain_id=world.products[0].domain_id,
        glossary_owner_id=world.owner.id,
    )
    world.db.add(private)
    world.db.flush()
    secret = BusinessTerm(
        name="Private business name",
        definition="Private definition",
        kind="business_attribute",
        glossary_id=private.id,
        business_term_owner_id=world.owner.id,
    )
    world.db.add(secret)
    world.db.flush()
    world.db.add(
        BusinessAttributeLogicalAttributeMapping(
            business_term_id=secret.id, logical_attribute_id=attribute.id
        )
    )
    world.db.flush()
    world.requester.role = "guest"
    graph = read_logical_explorer(
        world.db, world.requester, model.id, attribute_id=attribute.id
    )
    assert f"business:{secret.id}" not in {n.id for n in graph.nodes}
    assert "Private representation" not in graph.model_dump_json()
    assert "Private business name" not in graph.model_dump_json()
    assert f"business:{attr.id}" in {n.id for n in graph.nodes}
    assert graph.counts["business"] == 1


def test_unmapped_root_is_complete_stable_and_bounded(mapped):
    # Root-only results never expand siblings, and graph reads remain bulk bounded.
    world, _, _, model, entity, *_ = mapped
    empty = LogicalAttribute(
        name="Unmapped", code="EMPTY", logical_entity_id=entity.id, status="published"
    )
    world.db.add(empty)
    world.db.flush()
    statements = []

    def count(*args):
        # Count requests independently of card layout and browser selection.
        statements.append(args[2])

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        graph = read_logical_explorer(
            world.db, world.requester, model.id, attribute_id=empty.id
        )
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(graph.nodes) == 1 and graph.edges == []
    assert graph.counts["business"] == graph.counts["physical"] == 0
    assert graph.counts["logical"] == 1 and len(statements) <= 12
    assert (
        graph.model_dump()
        == read_logical_explorer(
            world.db, world.requester, model.id, attribute_id=empty.id
        ).model_dump()
    )


def test_logical_root_never_expands_other_mappings_of_a_business_concept(mapped):
    # A shared Business representation cannot pull its other logical concepts into this rooted visit.
    world, _, attr, model, entity, attribute, *_ = mapped
    sibling = LogicalAttribute(
        name="Other meaning",
        code="SIBLING",
        logical_entity_id=entity.id,
        status="published",
    )
    world.db.add(sibling)
    world.db.flush()
    world.db.add(
        BusinessAttributeLogicalAttributeMapping(
            business_term_id=attr.id, logical_attribute_id=sibling.id
        )
    )
    world.db.flush()
    graph = read_logical_explorer(
        world.db, world.requester, model.id, attribute_id=attribute.id
    )
    assert f"logical_attribute:{sibling.id}" not in {node.id for node in graph.nodes}
    assert graph.counts["logical"] == 1


def test_graph_limits_reject_incomplete_logical_results(mapped, monkeypatch):
    # Limits fail clearly instead of silently losing reachable implementations or products.
    world, _, _, model, entity, *_ = mapped
    import app.business_terms.explorer as service

    monkeypatch.setattr(service, "MAX_NODES", 1)
    with pytest.raises(HTTPException) as failure:
        read_logical_explorer(world.db, world.requester, model.id, entity_id=entity.id)
    assert failure.value.status_code == 422
