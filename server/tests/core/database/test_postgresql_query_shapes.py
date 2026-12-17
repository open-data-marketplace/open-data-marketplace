"""Keep PostgreSQL catalogue and locking contracts verifiable without database writes."""

from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import BigInteger, DateTime, Integer
from sqlalchemy import String as SQLString
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import CTE, CompoundSelect

from app.application_domains.model import ApplicationDomain
from app.application_domains.service import (
    lock_application_domain_hierarchy,
    validate_parent_application_domain,
)
from app.assets.model import Asset
from app.business_rules import repository as business_rules
from app.classifications.discovery import catalogue_relation, effective_relation
from app.comments import repository as comments
from app.core.database.locks import advisory_key
from app.core.database.types import String
from app.data_products.publication_service import semantic_release_order
from app.data_quality import service as quality_service
from app.data_quality.model import DataQualityCheck
from app.discovery.catalogue import PublicCatalogue
from app.domains.repository import lock_domain_hierarchy
from app.search import service as search_service
from app.search.registry import ENTITY_TYPES
from app.search.service import search_suggestions
from app.users.model import User


@pytest.mark.parametrize("include_tags", [False, True])
def test_public_catalogue_union_keeps_missing_domain_ids_numeric(include_tags: bool):
    # A kind without a Domain must not turn its empty identity into a text-valued UNION arm.
    with Session() as db:
        relation = PublicCatalogue(db).search_relation(include_tags=include_tags)
    assert isinstance(relation.element, CompoundSelect)
    for query in relation.element.selects:
        assert isinstance(query.selected_columns.domain_id.type, BigInteger)
        assert isinstance(query.selected_columns.updated_at.type, DateTime)
        assert isinstance(query.selected_columns.status.type, String)
    relation.select().compile(dialect=postgresql.dialect())


def test_classification_catalogue_types_optional_metadata_before_union():
    # Products and Tags omit Source System and Owner identities that other kinds may expose.
    effective = effective_relation()
    relation = catalogue_relation(User(id=1), effective)
    assert isinstance(relation.element, CompoundSelect)
    for query in relation.element.selects:
        for name in ("id", "domain_id", "source_system_id", "owner_id"):
            assert isinstance(query.selected_columns[name].type, BigInteger)
        assert isinstance(query.selected_columns.updated_at.type, DateTime)
        # Every family must constrain membership before its Search summaries enter the union.
        assert any(node is effective for node in visitors.iterate(query))
    relation.select().compile(dialect=postgresql.dialect())


def test_recursive_classification_kind_matches_inherited_unbounded_text():
    # Direct assignment labels and inherited kind labels must share PostgreSQL's recursive type.
    relation = effective_relation()
    anchors = [
        node.element.selects[0]
        for node in visitors.iterate(relation)
        if isinstance(node, CTE)
        and node.recursive
        and isinstance(node.element, CompoundSelect)
        and "target_type" in node.element.selected_columns
    ]
    assert anchors
    for anchor in anchors:
        kind_type = anchor.selected_columns.target_type.type
        assert isinstance(kind_type, String)
        assert kind_type.length is None
    relation.select().compile(dialect=postgresql.dialect())


def test_quality_check_lock_excludes_nullable_catalogue_details(monkeypatch):
    # Asset locks precede Check locks; eagerly loaded nullable context does not need a row lock.
    db = Mock(spec=Session)
    db.scalar.side_effect = [7, DataQualityCheck(id=13, asset_id=7, asset=Asset(id=7))]
    monkeypatch.setattr(quality_service, "lock_quality_assets", Mock())
    quality_service._check(db, 13, lock=True)
    statement = db.scalar.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert sql.endswith(f"FOR UPDATE OF {DataQualityCheck.__tablename__}")


def test_suggestions_union_types_optional_model_and_domain_identities():
    # All-kind typeahead includes families with and without a Logical Model or Data Domain.
    db = Mock(spec=Session)
    db.execute.return_value.mappings.return_value = []
    assert (
        search_suggestions(db, User(id=1, role="admin", is_disabled=False), "customer")
        == []
    )
    statement = db.execute.call_args.args[0]
    combined = statement.get_final_froms()[0]
    assert isinstance(combined.element, CompoundSelect)
    for query in combined.element.selects:
        for name in ("id", "logical_model_id", "domain_id"):
            assert isinstance(query.selected_columns[name].type, BigInteger)
        assert isinstance(query.selected_columns.relevance.type, Integer)
        assert isinstance(query.selected_columns.title.type, String)
    statement.compile(dialect=postgresql.dialect())


@pytest.mark.parametrize(
    "column_name",
    ["domain_id", "application_domain_id", "source_system_id", "owner_id"],
)
def test_search_facet_union_types_missing_identities_and_labels(column_name: str):
    # All four facet families can encounter catalogue kinds without that optional identity.
    db = Mock(spec=Session)
    db.execute.return_value.all.return_value = []
    actor = User(id=1, role="admin", is_disabled=False)
    assert (
        search_service._facet_options(
            db,
            lambda kind: search_service._statement(kind, "customer", actor),
            ENTITY_TYPES,
            column_name,
        )
        == []
    )
    statement = db.execute.call_args.args[0]
    combined = statement.get_final_froms()[0]
    assert isinstance(combined.element, CompoundSelect)
    for query in combined.element.selects:
        assert isinstance(query.selected_columns.id.type, BigInteger)
        assert isinstance(query.selected_columns.label.type, String)
    statement.compile(dialect=postgresql.dialect())


def test_search_count_union_has_consistent_identity_and_total_types():
    # Count projections do not carry optional metadata and must stay compatible across all kinds.
    class CountQueryCaptured(Exception):
        pass

    db = Mock(spec=Session)
    db.execute.side_effect = CountQueryCaptured
    with pytest.raises(CountQueryCaptured):
        search_service.search_marketplace(
            db, User(id=1, role="admin", is_disabled=False), "customer"
        )
    statement = db.execute.call_args.args[0]
    assert isinstance(statement, CompoundSelect)
    for query in statement.selects:
        assert isinstance(query.selected_columns.entity_type.type, SQLString)
        assert isinstance(query.selected_columns.total.type, Integer)
    statement.compile(dialect=postgresql.dialect())


def test_release_version_components_use_deterministic_collation():
    # Numeric release history must split exact version identifiers, not catalogue search text.
    ordering = semantic_release_order()
    assert len(ordering) == 4
    for component in ordering[:3]:
        sql = str(component.compile(dialect=postgresql.dialect()))
        assert 'split_part(data_product_release.version COLLATE "C",' in sql
        assert " AS INTEGER)" in sql


@pytest.mark.parametrize("kind", ["entities", "attributes", "checks"])
def test_business_rule_lookup_folds_computed_context(kind: str):
    # Model, Entity, Asset, and Source names all retain accent-insensitive literal matching.
    db = Mock(spec=Session)
    db.scalar.return_value = 0
    db.execute.return_value.mappings.return_value = []
    assert business_rules.lookup(db, kind, "Café_%", 0, 10).items == []
    statement = db.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert sql.count("marketplace_search_key(") == 4
    assert 'COLLATE "C"' in sql
    if kind != "entities":
        assert "marketplace_search_key(concat(" in sql


def test_current_comment_projection_locks_only_comment_not_nullable_authors():
    # Current conflict responses lock the Comment without locking missing human or agent authors.
    db = Mock(spec=Session)
    db.execute.return_value.mappings.return_value.first.return_value = None
    assert comments.get_view(db, 1, current=True) is None
    statement = db.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "LEFT OUTER JOIN users" in sql
    assert "LEFT OUTER JOIN external_agent" in sql
    assert sql.endswith("FOR UPDATE OF comments")


@pytest.mark.parametrize(
    ("lock_hierarchy", "fence_name"),
    [
        (lock_application_domain_hierarchy, "marketplace:application-domain-hierarchy"),
        (lock_domain_hierarchy, "marketplace:data-domain-hierarchy"),
    ],
)
def test_hierarchy_fence_precedes_fresh_population_read(lock_hierarchy, fence_name):
    # Waiting moves must see children inserted by the previous writer, not a pre-lock snapshot.
    db = Mock(spec=Session)
    events = []
    db.connection.return_value.execute.side_effect = lambda *_args: events.append(
        "fence"
    )
    result = Mock()
    result.all.return_value = []
    db.scalars.side_effect = lambda _statement: events.append("read") or result
    assert lock_hierarchy(db) == {}
    assert events == ["fence", "read"]
    call = db.connection.return_value.execute.call_args
    assert str(call.args[0]) == "SELECT pg_advisory_xact_lock(:key)"
    assert call.args[1] == {"key": advisory_key(fence_name)}


def test_new_child_changes_whether_a_branch_move_exceeds_maximum_depth():
    # A formerly legal move must be rejected after a competing create adds a third branch level.
    hierarchy = {
        1: ApplicationDomain(id=1, parent_application_domain_id=None),
        2: ApplicationDomain(id=2, parent_application_domain_id=1),
        3: ApplicationDomain(id=3, parent_application_domain_id=None),
    }
    validate_parent_application_domain(3, 1, hierarchy)
    hierarchy[4] = ApplicationDomain(id=4, parent_application_domain_id=2)
    with pytest.raises(HTTPException) as error:
        validate_parent_application_domain(3, 1, hierarchy)
    assert error.value.status_code == 422
