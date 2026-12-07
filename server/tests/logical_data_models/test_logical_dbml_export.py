"""Verify semantic DBML projection, official parsing and authenticated download contracts."""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.logical_data_models import dbml_export, diagram_service, router
from app.logical_data_models.dbml_export import DbmlSettings, serialize_dbml
from app.logical_data_models.schemas import (
    LogicalDataModelDiagram,
    LogicalDiagramAttribute,
    LogicalDiagramAttributeReference,
    LogicalDiagramCapabilities,
    LogicalDiagramCompleteness,
    LogicalDiagramCompletenessWarning,
    LogicalDiagramDataType,
    LogicalDiagramEdge,
    LogicalDiagramModel,
    LogicalDiagramNode,
    LogicalDiagramSummary,
)
from app.main import app

PARSER = Path(__file__).resolve().parents[3] / "client/scripts/validate-dbml.mjs"


def attribute(identity: int) -> LogicalDiagramAttribute:
    # Attributes carry explicit metadata; names are deliberately not physical type hints.
    return LogicalDiagramAttribute(
        id=identity,
        handle_id=f"attribute:{identity}",
        name=f"Field {identity}",
        code=f"FIELD_{identity}",
        definition=None,
        ordinal=identity,
        data_type="varchar",
        display_type="varchar(32)",
        length=32,
        precision=None,
        scale=None,
        logical_data_type=None,
        is_primary_identifier=False,
        is_foreign_identifier=False,
        is_mandatory=False,
        is_functionally_mandatory=False,
        is_personal_data=False,
        gdpr_rating=None,
    )


def semantic_model() -> LogicalDataModelDiagram:
    # Two tables and an explicit pair exercise actual reference resolution in the parser.
    nodes = [
        LogicalDiagramNode(
            id=f"entity:{identity}",
            logical_entity_id=identity,
            logical_data_model_id=1,
            logical_data_model_code="POLICY",
            logical_data_model_name="Policy model",
            name=f"Entity {identity}",
            code=f"ENTITY_{identity}",
            definition=None,
            ordinal=identity,
            attributes=[attribute(identity * 10), attribute(identity * 10 + 1)],
        )
        for identity in (1, 2)
    ]
    edge = LogicalDiagramEdge(
        id="relationship:1:pair:1",
        logical_relationship_id=1,
        label="holds",
        inverse_label=None,
        definition=None,
        source_node_id=nodes[0].id,
        target_node_id=nodes[1].id,
        source_handle="attribute:10",
        target_handle="attribute:20",
        source_attribute=LogicalDiagramAttributeReference(
            id=10, name="Field 10", code="FIELD_10"
        ),
        target_attribute=LogicalDiagramAttributeReference(
            id=20, name="Field 20", code="FIELD_20"
        ),
        source_cardinality=diagram_service._cardinality("EXACTLY_ONE"),
        target_cardinality=diagram_service._cardinality("ZERO_OR_MANY"),
        is_identifying=False,
        attribute_pair_ordinal=0,
    )
    return LogicalDataModelDiagram(
        model=LogicalDiagramModel(
            id=1,
            name="Policy – 保険",
            code="POLICY",
            description="Logical policies",
            version="v1",
            status="published",
        ),
        scope="model",
        nodes=nodes,
        edges=[edge],
        boundary_references=[],
        related_models=[],
        completeness=LogicalDiagramCompleteness(
            is_complete=True, scope="model", warnings=[]
        ),
        capabilities=LogicalDiagramCapabilities(
            supports_external_expansion=True,
            supports_attribute_relationships=True,
            supports_composite_relationships=True,
            supports_self_relationships=True,
        ),
        summary=LogicalDiagramSummary(
            model_entity_count=2,
            model_attribute_count=4,
            node_count=2,
            returned_attribute_count=4,
            edge_count=1,
            boundary_reference_count=0,
        ),
    )


def parse(content: bytes):
    # The official maintained parser is a dev dependency, never a FastAPI runtime requirement.
    result = subprocess.run(
        ["node", str(PARSER)],
        input=content,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()
    return json.loads(result.stdout)


def test_tables_columns_types_requiredness_and_single_identifier():
    model = semantic_model()
    first, second = model.nodes[0].attributes
    first.is_primary_identifier = True
    first.is_mandatory = True
    second.is_functionally_mandatory = True
    second.data_type, second.length, second.precision, second.scale = (
        "decimal",
        None,
        12,
        4,
    )
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    table = parsed["schemas"][0]["tables"][0]
    assert [field["name"] for field in table["fields"]] == ["FIELD_10", "FIELD_11"]
    assert table["fields"][0]["pk"] is True
    assert table["fields"][0]["not_null"] is True
    assert table["fields"][1].get("not_null") is not True
    assert table["fields"][1]["type"]["type_name"] == "decimal(12,4)"
    assert "12,4" in content.decode()
    refs = [ref for schema in parsed["schemas"] for ref in schema["refs"]]
    assert len(refs) == 1
    assert {endpoint["tableName"] for endpoint in refs[0]["endpoints"]} == {
        "ENTITY_1",
        "ENTITY_2",
    }
    assert "Functional mandatory: True" in content.decode()
    assert "database_type" not in content.decode()
    assert "attribute:" not in content.decode()
    assert "relationship:" not in content.decode()


def test_composite_pairs_are_one_ordered_reference_not_independent_constraints():
    model = semantic_model()
    original = model.edges[0]
    model.edges.append(
        original.model_copy(
            update={
                "id": "second-pair",
                "attribute_pair_ordinal": 1,
                "source_attribute": LogicalDiagramAttributeReference(
                    id=11, name="Field 11", code="FIELD_11"
                ),
                "target_attribute": LogicalDiagramAttributeReference(
                    id=21, name="Field 21", code="FIELD_21"
                ),
            }
        )
    )
    model.edges.reverse()
    for item in model.nodes[0].attributes:
        item.is_primary_identifier = True
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    refs = [ref for schema in parsed["schemas"] for ref in schema["refs"]]
    assert len(refs) == 1
    assert [endpoint["fieldNames"] for endpoint in refs[0]["endpoints"]] == [
        ["FIELD_10", "FIELD_11"],
        ["FIELD_20", "FIELD_21"],
    ]
    assert not any(field["pk"] for field in parsed["schemas"][0]["tables"][0]["fields"])
    assert "ambiguous primary identifier" in content.decode()


@pytest.mark.parametrize(
    "kind",
    ["empty", "no_attributes", "unknown_type", "unknown_cardinality", "entity_only"],
)
def test_expected_projection_losses_remain_parseable_and_explicit(kind: str):
    model = semantic_model()
    expected = ""
    if kind == "empty":
        model.nodes, model.edges = [], []
    elif kind == "no_attributes":
        model.nodes[0].attributes, model.edges = [], []
        expected = "Table is omitted"
    elif kind == "unknown_type":
        model.nodes[0].attributes[0].data_type = None
        expected = "unknown datatype"
    elif kind == "unknown_cardinality":
        model.edges[0].source_cardinality = None
        expected = "unknown cardinality"
    else:
        model.edges[0].source_attribute = model.edges[0].target_attribute = None
        expected = "Entity-only"
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    assert expected in content.decode()
    if kind in {"empty", "unknown_cardinality", "entity_only", "no_attributes"}:
        assert not any(schema["refs"] for schema in parsed["schemas"])
    if kind == "unknown_type":
        assert (
            parsed["schemas"][0]["tables"][0]["fields"][0]["type"]["type_name"]
            == "UNKNOWN"
        )


def test_escaping_unicode_reserved_words_collisions_and_injection():
    model = semantic_model()
    attack = """' " \\ \n ''' */ //\nTable injected { evil int }\x00\u2028"""
    model.model.description = attack
    for node in model.nodes:
        node.name, node.code, node.definition = "select", "not a code", attack
        for item in node.attributes:
            item.name, item.code, item.definition = "名前", "invalid code", attack
            item.data_type = 'custom "type"\\type'
            item.length = None
    model.edges[0].label = attack
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    tables = parsed["schemas"][0]["tables"]
    assert len(tables) == 2
    assert len({table["name"] for table in tables}) == 2
    assert len({field["name"] for field in tables[0]["fields"]}) == 2
    assert tables[0]["fields"][0]["type"]["type_name"] == 'custom "type"\\type'
    assert "Table injected" in tables[0]["note"]
    assert b"\x00" not in content


@pytest.mark.parametrize(
    ("source", "target", "operator"),
    [
        ("EXACTLY_ONE", "EXACTLY_ONE", "-"),
        ("EXACTLY_ONE", "ZERO_OR_MANY", "<"),
        ("MANY", "ZERO_OR_ONE", ">"),
        ("MANY", "ONE_OR_MANY", "<>"),
    ],
)
def test_cardinality_direction_and_self_references(source, target, operator):
    model = semantic_model()
    edge = model.edges[0]
    edge.source_cardinality = diagram_service._cardinality(source)
    edge.target_cardinality = diagram_service._cardinality(target)
    edge.target_node_id = edge.source_node_id
    edge.target_attribute = LogicalDiagramAttributeReference(
        id=11, name="Field 11", code="FIELD_11"
    )
    content = serialize_dbml(model, DbmlSettings())
    assert f" {operator} " in content.decode()
    assert sum(len(schema["refs"]) for schema in parse(content)["schemas"]) == 1


def test_invalid_ownership_composite_order_and_loader_integrity_are_rejected():
    model = semantic_model()
    model.edges[0].source_attribute = LogicalDiagramAttributeReference(
        id=21, name="wrong owner", code="BAD"
    )
    with pytest.raises(HTTPException) as error:
        serialize_dbml(model, DbmlSettings())
    assert error.value.status_code == 409
    model = semantic_model()
    model.completeness.warnings.append(
        LogicalDiagramCompletenessWarning(
            code="invalid_attribute_pair", message="Not safe"
        )
    )
    with pytest.raises(HTTPException):
        serialize_dbml(model, DbmlSettings())


def test_limits_determinism_and_safe_unicode_filename():
    model = semantic_model()
    assert serialize_dbml(model, DbmlSettings()) == serialize_dbml(
        model.model_copy(deep=True), DbmlSettings()
    )
    for settings in [
        DbmlSettings(max_entities=1),
        DbmlSettings(max_attributes=1),
        DbmlSettings(max_output_bytes=1024),
    ]:
        with pytest.raises(HTTPException) as error:
            serialize_dbml(model, settings)
        assert error.value.status_code == 413
    disposition = dbml_export._disposition("../../保険\r\nx-header: injected")
    assert "\r" not in disposition and "\n" not in disposition
    assert "../" not in disposition and "filename*=UTF-8''" in disposition
    assert ".dbml" in dbml_export._disposition("!!!")


def test_multiple_named_and_unnamed_relationships_and_reusable_logical_types():
    model = semantic_model()
    model.edges[0].label = ""
    second = model.edges[0].model_copy(deep=True)
    second.logical_relationship_id = 2
    second.id = "second-relationship"
    second.source_attribute = LogicalDiagramAttributeReference(
        id=11, name="Field 11", code="FIELD_11"
    )
    second.target_attribute = LogicalDiagramAttributeReference(
        id=21, name="Field 21", code="FIELD_21"
    )
    model.edges.append(second)
    item = model.nodes[0].attributes[1]
    item.data_type, item.length = None, None
    item.logical_data_type = LogicalDiagramDataType(
        id=8, name="Policy Identifier", code="POLICY_ID", base_data_type="uuid"
    )
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    refs = [ref for schema in parsed["schemas"] for ref in schema["refs"]]
    assert len(refs) == 2 and len({ref["name"] for ref in refs}) == 2
    field = parsed["schemas"][0]["tables"][0]["fields"][1]
    assert field["type"]["type_name"] == "Policy Identifier"
    assert "Logical Data Type: Policy Identifier" in field["note"]


def test_duplicate_endpoint_relationships_are_preserved_with_explicit_parser_limitation():
    model = semantic_model()
    second = model.edges[0].model_copy(deep=True)
    second.logical_relationship_id = 2
    second.id = "second-relationship"
    model.edges.append(second)
    content = serialize_dbml(model, DbmlSettings())
    parsed = parse(content)
    assert sum(len(schema["refs"]) for schema in parsed["schemas"]) == 1
    assert "DBML forbids duplicate Ref endpoints" in content.decode()
    assert "identity: 1;" in content.decode() and "identity: 2;" in content.decode()


def test_export_relationship_and_composite_order_limits():
    model = semantic_model()
    model.edges.append(model.edges[0].model_copy(update={"logical_relationship_id": 2}))
    with pytest.raises(HTTPException) as error:
        serialize_dbml(model, DbmlSettings(max_relationships=1))
    assert error.value.status_code == 413
    model = semantic_model()
    second = model.edges[0].model_copy(deep=True)
    second.attribute_pair_ordinal = None
    second.source_attribute = LogicalDiagramAttributeReference(
        id=11, name="Field 11", code="FIELD_11"
    )
    second.target_attribute = LogicalDiagramAttributeReference(
        id=21, name="Field 21", code="FIELD_21"
    )
    model.edges.append(second)
    with pytest.raises(HTTPException) as error:
        serialize_dbml(model, DbmlSettings())
    assert error.value.status_code == 409


def test_snapshot_loading_and_external_configuration(monkeypatch: pytest.MonkeyPatch):
    db = MagicMock(spec=Session)
    db.connection.return_value.get_isolation_level.return_value = "REPEATABLE READ"
    loader = MagicMock(return_value=semantic_model())
    monkeypatch.setattr(diagram_service, "get_logical_data_model_diagram", loader)
    result = dbml_export.export_dbml(db, 1, include_external=True)
    assert result.content
    loader.assert_called_once_with(db, 1, include_external=True, for_export=True)
    db.commit.assert_not_called()
    db.connection.return_value.get_isolation_level.return_value = "READ COMMITTED"
    with pytest.raises(HTTPException) as error:
        dbml_export.export_dbml(db, 1, include_external=False)
    assert error.value.status_code == 503
    monkeypatch.setenv("LOGICAL_DBML_ALLOW_EXTERNAL", "false")
    with pytest.raises(HTTPException) as error:
        dbml_export.export_dbml(db, 1, include_external=True)
    assert error.value.status_code == 422


def test_authenticated_http_response_and_errors(monkeypatch: pytest.MonkeyPatch):
    db = MagicMock(spec=Session)
    db.connection.return_value.get_isolation_level.return_value = "READ COMMITTED"
    db.info = {"request": "fixture-attribution"}
    bind = MagicMock(spec=Engine)
    db.get_bind.return_value = bind
    snapshot = MagicMock(spec=Session)
    snapshot.connection.return_value.get_isolation_level.return_value = (
        "REPEATABLE READ"
    )
    factory = MagicMock()
    factory.return_value.__enter__.return_value = snapshot
    monkeypatch.setattr(router, "Session", factory)
    monkeypatch.setattr(
        diagram_service,
        "get_logical_data_model_diagram",
        lambda *_args, **_kwargs: semantic_model(),
    )
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: object()
    try:
        with TestClient(app) as client:
            response = client.get("/logical-data-models/1/exports/dbml")
            assert response.status_code == 200
            assert response.headers["content-type"] == "text/plain; charset=utf-8"
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["content-disposition"].startswith("attachment;")
            parse(response.content)
            # Authentication's transaction stays untouched while export uses an independently closed snapshot.
            bind.execution_options.assert_called_once_with(
                isolation_level="REPEATABLE READ"
            )
            factory.assert_called_once_with(
                bind=bind.execution_options.return_value, info=db.info
            )
            db.commit.assert_not_called()
            factory.return_value.__exit__.assert_called_once()

            def missing(*_args, **_kwargs):
                raise HTTPException(404, "Logical Data Model not found")

            monkeypatch.setattr(
                diagram_service, "get_logical_data_model_diagram", missing
            )
            response = client.get("/logical-data-models/999/exports/dbml")
            assert response.status_code == 404
            assert "content-disposition" not in response.headers

            def unauthorized():
                raise HTTPException(401, "Not authenticated")

            app.dependency_overrides[get_current_user] = unauthorized
            assert client.get("/logical-data-models/1/exports/dbml").status_code == 401
    finally:
        app.dependency_overrides.clear()
