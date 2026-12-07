"""Verify the bounded Logical Data Model diagram contract on PostgreSQL."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.logical_data_models.dbml_export import export_dbml
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.main import app

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


def test_dbml_export_scope_integrity_and_bounded_queries(
    diagram_client: tuple[Session, TestClient, Engine],
) -> None:
    # Published semantic exports retain one composite Ref and never leak hidden endpoints.
    db, client, catalogue = diagram_client
    model, private_values = _diagram_graph(db, uuid4().hex)
    mismatch = db.scalar(
        select(LogicalRelationship).where(
            LogicalRelationship.name == "invalid owner relation",
            LogicalRelationship.source_entity_id.in_(
                select(LogicalEntity.id).where(
                    LogicalEntity.logical_data_model_id == model.id
                )
            ),
        )
    )
    assert mismatch is not None
    mismatch.status = "retired"
    # The HTTP export opens an independent snapshot and must see committed metadata.
    db.commit()
    statements: list[str] = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(catalogue, "before_cursor_execute", record)
    try:
        response = client.get(f"/logical-data-models/{model.id}/exports/dbml")
    finally:
        event.remove(catalogue, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    assert len(statements) <= 7
    assert sum(line.startswith("Ref ") for line in response.text.splitlines()) == 1
    assert all(value not in response.text for value in private_values)
    expanded = export_dbml(db, model.id, include_external=True).content.decode()
    assert private_values[-2] in expanded
    assert private_values[0] not in expanded
    mismatch.status = "published"
    db.commit()
    assert (
        client.get(f"/logical-data-models/{model.id}/exports/dbml").status_code == 409
    )


def test_dbml_does_not_export_partial_composite_mapping(
    diagram_client: tuple[Session, TestClient, Engine],
) -> None:
    # A hidden member removes the whole relationship, not just that member's constraint.
    db, _client, _catalogue = diagram_client
    model, _private_values = _diagram_graph(db, uuid4().hex)
    for relation in db.scalars(
        select(LogicalRelationship).where(
            LogicalRelationship.name == "invalid owner relation"
        )
    ):
        relation.status = "retired"
    tenant = db.scalar(
        select(LogicalAttribute)
        .join(LogicalEntity)
        .where(
            LogicalEntity.logical_data_model_id == model.id,
            LogicalAttribute.name == "Tenant ID",
        )
    )
    assert tenant is not None
    tenant.status = "draft"
    db.flush()
    content = export_dbml(db, model.id, include_external=False).content.decode()
    assert not any(line.startswith("Ref ") for line in content.splitlines())
    assert "Some content is outside the published export" in content


@pytest.fixture
def diagram_client(
    mysql_catalogue: tuple[Engine, Config],
) -> Generator[tuple[Session, TestClient, Engine], None, None]:
    catalogue, _config = mysql_catalogue
    # The owned catalogue retires committed fixtures; direct exports require a repeatable snapshot too.
    with Session(
        bind=catalogue.execution_options(isolation_level="REPEATABLE READ"),
        expire_on_commit=False,
    ) as db:
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: object()
        try:
            yield db, TestClient(app), catalogue
        finally:
            app.dependency_overrides.clear()
            db.rollback()


def _diagram_graph(db: Session, suffix: str) -> tuple[LogicalDataModel, list[str]]:
    model = LogicalDataModel(
        name=f"Party model {suffix}",
        code=f"PARTY_{suffix}",
        description="Published party identities",
        version="1.0",
        status="published",
    )
    external_model = LogicalDataModel(
        name=f"Claims model {suffix}",
        code=f"CLAIMS_{suffix}",
        status="published",
    )
    hidden_model = LogicalDataModel(
        name=f"Secret model {suffix}",
        code=f"SECRET_{suffix}",
        status="draft",
    )
    party = LogicalEntity(
        logical_data_model=model,
        name="Party",
        code=f"PARTY_ENTITY_{suffix}",
        status="published",
        ordinal=0,
    )
    policyholder = LogicalEntity(
        logical_data_model=model,
        name="Policyholder",
        code=f"POLICYHOLDER_{suffix}",
        status="published",
        ordinal=1,
    )
    claim = LogicalEntity(
        logical_data_model=external_model,
        name="Claim",
        code=f"CLAIM_{suffix}",
        status="published",
        ordinal=0,
    )
    hidden_entity = LogicalEntity(
        logical_data_model=hidden_model,
        name=f"SecretEntity_{suffix}",
        code=f"SECRET_ENTITY_{suffix}",
        status="published",
    )
    party_type = LogicalDataType(
        logical_data_model=model,
        name="Party Identifier",
        code=f"PARTY_IDENTIFIER_{suffix}",
        base_data_type="bigint",
        status="published",
    )
    foreign_type = LogicalDataType(
        logical_data_model=external_model,
        name="Private cross-model type",
        code=f"PRIVATE_TYPE_{suffix}",
        base_data_type="varchar",
        status="published",
    )
    party_id = LogicalAttribute(
        logical_entity=party,
        logical_data_type=party_type,
        name="Party ID",
        code=f"PARTY_ID_{suffix}",
        data_type="BIGINT",
        is_primary_identifier=True,
        status="published",
        ordinal=0,
    )
    tenant_id = LogicalAttribute(
        logical_entity=party,
        name="Tenant ID",
        code=f"TENANT_ID_{suffix}",
        data_type="VARCHAR",
        length=32,
        status="published",
        ordinal=1,
    )
    holder_party_id = LogicalAttribute(
        logical_entity=policyholder,
        logical_data_type=party_type,
        name="Holder Party ID",
        code=f"HOLDER_PARTY_ID_{suffix}",
        data_type="BIGINT",
        is_foreign_identifier=True,
        status="published",
        ordinal=0,
    )
    holder_tenant_id = LogicalAttribute(
        logical_entity=policyholder,
        logical_data_type=foreign_type,
        name="Holder Tenant ID",
        code=f"HOLDER_TENANT_ID_{suffix}",
        data_type="VARCHAR(32)",
        length=32,
        status="published",
        ordinal=1,
    )
    claim_policyholder_id = LogicalAttribute(
        logical_entity=claim,
        logical_data_type=foreign_type,
        name=f"ExternalAttribute_{suffix}",
        code=f"EXTERNAL_ATTRIBUTE_{suffix}",
        data_type="CUSTOM_IDENTIFIER",
        status="published",
        ordinal=0,
    )
    hidden_attribute = LogicalAttribute(
        logical_entity=hidden_entity,
        name=f"HiddenAttribute_{suffix}",
        code=f"HIDDEN_ATTRIBUTE_{suffix}",
        data_type="SECRET",
        status="published",
    )
    internal_relationship = LogicalRelationship(
        logical_data_model=model,
        source_entity=party,
        target_entity=policyholder,
        name="has role",
        source_cardinality="EXACTLY_ONE",
        target_cardinality="ZERO_OR_MANY",
        status="published",
    )
    self_relationship = LogicalRelationship(
        logical_data_model=model,
        source_entity=party,
        target_entity=party,
        name="has predecessor",
        source_cardinality="UNSPECIFIED",
        target_cardinality="UNSPECIFIED",
        status="published",
    )
    external_relationship = LogicalRelationship(
        logical_data_model=model,
        source_entity=policyholder,
        target_entity=claim,
        name="is referenced by claim",
        source_cardinality="MANY",
        target_cardinality="EXACTLY_ONE",
        status="published",
    )
    hidden_relationship = LogicalRelationship(
        logical_data_model=model,
        source_entity=party,
        target_entity=hidden_entity,
        name="secret relation",
        status="published",
    )
    mismatched_owner_relationship = LogicalRelationship(
        logical_data_model=external_model,
        source_entity=party,
        target_entity=claim,
        name="invalid owner relation",
        status="published",
    )
    db.add_all(
        [
            model,
            external_model,
            hidden_model,
            party,
            policyholder,
            claim,
            hidden_entity,
            party_type,
            foreign_type,
            party_id,
            tenant_id,
            holder_party_id,
            holder_tenant_id,
            claim_policyholder_id,
            hidden_attribute,
            internal_relationship,
            self_relationship,
            external_relationship,
            hidden_relationship,
            mismatched_owner_relationship,
        ]
    )
    db.flush()
    db.add_all(
        [
            LogicalRelationshipAttributePair(
                relationship_id=internal_relationship.id,
                source_entity_id=party.id,
                target_entity_id=policyholder.id,
                source_attribute_id=party_id.id,
                target_attribute_id=holder_party_id.id,
                ordinal=0,
            ),
            LogicalRelationshipAttributePair(
                relationship_id=internal_relationship.id,
                source_entity_id=party.id,
                target_entity_id=policyholder.id,
                source_attribute_id=tenant_id.id,
                target_attribute_id=holder_tenant_id.id,
                ordinal=1,
            ),
            LogicalRelationshipAttributePair(
                relationship_id=external_relationship.id,
                source_entity_id=policyholder.id,
                target_entity_id=claim.id,
                source_attribute_id=holder_party_id.id,
                target_attribute_id=claim_policyholder_id.id,
                ordinal=0,
            ),
        ]
    )
    db.flush()
    return model, [
        f"SecretEntity_{suffix}",
        f"SECRET_ENTITY_{suffix}",
        f"HiddenAttribute_{suffix}",
        f"HIDDEN_ATTRIBUTE_{suffix}",
        f"ExternalAttribute_{suffix}",
        f"EXTERNAL_ATTRIBUTE_{suffix}",
    ]


def test_diagram_scopes_published_graph_and_preserves_relationship_semantics(
    diagram_client: tuple[Session, TestClient, Engine],
) -> None:
    db, client, _catalogue = diagram_client
    model, private_values = _diagram_graph(db, uuid4().hex)

    model_response = client.get(
        f"/logical-data-models/{model.id}/diagram",
    )
    assert model_response.status_code == 200, model_response.text
    diagram = model_response.json()
    assert diagram["scope"] == "model"
    assert diagram["model"]["status"] == "published"
    assert [node["name"] for node in diagram["nodes"]] == ["Party", "Policyholder"]
    party_node = diagram["nodes"][0]
    assert [attribute["name"] for attribute in party_node["attributes"]] == [
        "Party ID",
        "Tenant ID",
    ]
    assert [attribute["handle_id"] for attribute in party_node["attributes"]] == [
        f"attribute:{attribute['id']}" for attribute in party_node["attributes"]
    ]
    assert party_node["attributes"][0]["logical_data_type"]["name"] == (
        "Party Identifier"
    )
    assert party_node["attributes"][1]["display_type"] == "VARCHAR(32)"
    assert diagram["nodes"][1]["attributes"][1]["display_type"] == "VARCHAR(32)"
    assert len(diagram["edges"]) == 3
    assert [
        edge["attribute_pair_ordinal"]
        for edge in diagram["edges"]
        if edge["source_attribute"] is not None
    ] == [0, 1]
    first_pair = next(
        edge
        for edge in diagram["edges"]
        if edge["label"] == "has role" and edge["attribute_pair_ordinal"] == 0
    )
    assert first_pair["source_attribute"]["name"] == "Party ID"
    assert first_pair["target_attribute"]["name"] == "Holder Party ID"
    assert first_pair["source_handle"] == party_node["attributes"][0]["handle_id"]
    assert (
        first_pair["target_handle"] == diagram["nodes"][1]["attributes"][0]["handle_id"]
    )
    assert first_pair["source_cardinality"] == {
        "value": "EXACTLY_ONE",
        "minimum": 1,
        "maximum": 1,
        "maximum_is_unbounded": False,
    }
    assert first_pair["target_cardinality"] == {
        "value": "ZERO_OR_MANY",
        "minimum": 0,
        "maximum": None,
        "maximum_is_unbounded": True,
    }
    self_edge = next(
        edge for edge in diagram["edges"] if edge["label"] == "has predecessor"
    )
    assert self_edge["source_node_id"] == self_edge["target_node_id"]
    assert self_edge["source_cardinality"] is None
    assert len(diagram["boundary_references"]) == 1
    boundary = diagram["boundary_references"][0]
    assert boundary["external_endpoint"]["logical_entity_name"] == "Claim"
    assert boundary["external_endpoint_role"] == "target"
    assert "ExternalAttribute_" not in model_response.text
    assert "EXTERNAL_ATTRIBUTE_" not in model_response.text
    assert "Secret model" not in model_response.text
    assert diagram["related_models"][0]["name"].startswith("Claims model")
    assert diagram["completeness"]["is_complete"] is False
    assert "hidden_endpoint" in {
        warning["code"] for warning in diagram["completeness"]["warnings"]
    }
    assert "relationship_ownership_mismatch" in {
        warning["code"] for warning in diagram["completeness"]["warnings"]
    }
    assert diagram["summary"] == {
        "model_entity_count": 2,
        "model_attribute_count": 4,
        "node_count": 2,
        "returned_attribute_count": 4,
        "edge_count": 3,
        "boundary_reference_count": 1,
    }

    expanded_response = client.get(
        f"/logical-data-models/{model.id}/diagram",
        params={"include_external": "true"},
    )
    assert expanded_response.status_code == 200, expanded_response.text
    expanded = expanded_response.json()
    assert expanded["scope"] == "one_hop"
    # One-hop nodes retain the documented ordinal/name ordering across model boundaries.
    assert [node["name"] for node in expanded["nodes"]] == [
        "Claim",
        "Party",
        "Policyholder",
    ]
    expanded_nodes = {node["name"]: node for node in expanded["nodes"]}
    assert len(expanded["boundary_references"]) == 0
    assert len(expanded["edges"]) == 4
    external_edge = next(
        edge for edge in expanded["edges"] if edge["label"] == "is referenced by claim"
    )
    assert external_edge["source_attribute"]["name"] == "Holder Party ID"
    assert external_edge["target_attribute"]["name"].startswith("ExternalAttribute_")
    assert external_edge["target_attribute"]["id"] > 0
    assert expanded_nodes["Claim"]["attributes"][0]["display_type"] == (
        "CUSTOM_IDENTIFIER"
    )
    assert external_edge["source_cardinality"] == {
        "value": "MANY",
        "minimum": None,
        "maximum": None,
        "maximum_is_unbounded": False,
    }
    assert expanded_nodes["Policyholder"]["attributes"][1]["logical_data_type"] is None
    assert expanded_nodes["Claim"]["attributes"][0]["logical_data_type"]["name"] == (
        "Private cross-model type"
    )
    assert expanded["summary"]["model_attribute_count"] == 4
    assert expanded["summary"]["returned_attribute_count"] == 5

    repeated = client.get(
        f"/logical-data-models/{model.id}/diagram",
        params={"include_external": "true"},
    )
    assert repeated.json() == expanded
    assert all(value not in repeated.text for value in private_values[:4])


def test_diagram_queries_are_bulk_bounded_and_unpublished_models_are_hidden(
    diagram_client: tuple[Session, TestClient, Engine],
) -> None:
    db, client, catalogue = diagram_client
    model, _private_values = _diagram_graph(db, uuid4().hex)
    statements: list[str] = []

    def count_query(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(catalogue, "before_cursor_execute", count_query)
    try:
        response = client.get(
            f"/logical-data-models/{model.id}/diagram",
            params={"include_external": "true"},
        )
    finally:
        event.remove(catalogue, "before_cursor_execute", count_query)

    assert response.status_code == 200, response.text
    # The experience gate reads its settings once before the five diagram queries.
    assert len(statements) == 6
    assert sum("FROM application_feature_scope" in sql for sql in statements) == 1
    hidden_model = db.scalar(
        select(LogicalDataModel).where(LogicalDataModel.code.like("SECRET_%"))
    )
    assert hidden_model is not None
    assert (
        client.get(f"/logical-data-models/{hidden_model.id}/diagram").status_code == 404
    )


def test_diagram_refuses_to_truncate_when_node_limit_is_exceeded(
    diagram_client: tuple[Session, TestClient, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.logical_data_models import diagram_service

    db, client, _catalogue = diagram_client
    model = LogicalDataModel(
        name="Oversized model",
        code=f"OVERSIZED_{uuid4().hex}",
        status="published",
    )
    db.add_all(
        [
            model,
            LogicalEntity(
                logical_data_model=model,
                name="First",
                code=f"FIRST_{uuid4().hex}",
                status="published",
            ),
            LogicalEntity(
                logical_data_model=model,
                name="Second",
                code=f"SECOND_{uuid4().hex}",
                status="published",
            ),
        ]
    )
    db.flush()
    monkeypatch.setattr(diagram_service, "MAX_DIAGRAM_NODES", 1)

    response = client.get(f"/logical-data-models/{model.id}/diagram")
    assert response.status_code == 413
    assert response.json() == {
        "detail": "Logical Data Model diagram exceeds the supported graph size."
    }


def test_attribute_pair_constraints_require_relationship_endpoint_ownership(
    diagram_client: tuple[Session, TestClient, Engine],
) -> None:
    db, _client, _catalogue = diagram_client
    _model, _private_values = _diagram_graph(db, uuid4().hex)
    relationship = db.scalar(
        select(LogicalRelationship).where(LogicalRelationship.name == "has role")
    )
    assert relationship is not None
    party_attribute = db.scalar(
        select(LogicalAttribute).where(
            LogicalAttribute.logical_entity_id == relationship.source_entity_id,
            LogicalAttribute.code.like("PARTY_ID_%"),
        )
    )
    assert party_attribute is not None

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            LogicalRelationshipAttributePair(
                relationship_id=relationship.id,
                source_entity_id=relationship.source_entity_id,
                target_entity_id=relationship.target_entity_id,
                source_attribute_id=party_attribute.id,
                target_attribute_id=party_attribute.id,
                ordinal=99,
            )
        )
        db.flush()
