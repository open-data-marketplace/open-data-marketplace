"""All public overview cards share recorded metadata and existing read-only contracts."""

from sqlalchemy import select

from app.assets import attribute_service
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.relationship_service import read_asset_detail
from app.core.database.session import get_db
from app.discovery.asset_metadata import overview_metadata
from app.main import app
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.core.test_access_modes_mysql import pytestmark as pytestmark


def test_public_overview_exposes_properties_and_technical_identity(catalogue):
    # An anonymous reader sees the same displayed properties, source identity and ownership as a catalogue reader.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    asset = db.get(Asset, ids["asset"])
    assert asset is not None
    definition = AssetAttributeType(
        asset_type_id=asset.asset_type_id,
        code="overview_probe",
        name="Overview property",
        data_type="string",
        is_required=True,
    )
    db.add(definition)
    db.flush()
    attribute_service.apply_attribute_values(
        asset, {definition.code: "Recorded public value"}, db
    )
    asset.external_id = "source-object-123"
    asset.metadata_json = {
        "secret": "HIDDEN_INTERNAL",
        "_source_sync": {
            "lineage": "HIDDEN_LINEAGE",
            "properties": {
                "view_definition": "SELECT recorded_metadata FROM example",
                "secret": "HIDDEN_SECRET",
            },
        },
    }
    db.flush()
    expected = read_asset_detail(asset.id, db, include_relationships=False)
    assert expected.source_system is not None
    response = client.get(f"/api/public/assets/{asset.id}")
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["attributes"] == expected.attributes.model_dump(mode="json")
    assert detail["source_system"] == expected.source_system.model_dump(mode="json")
    assert detail["source_system_id"] == asset.source_system_id
    assert detail["external_id"] == asset.external_id
    assert detail["external_qualified_name"] == asset.external_qualified_name
    assert detail["hierarchy"][0]["type"] == "source_system"
    assert detail["metadata_json"] == {
        "_source_sync": {
            "properties": {"view_definition": "SELECT recorded_metadata FROM example"}
        }
    }
    assert (
        "HIDDEN_INTERNAL" not in response.text
        and "HIDDEN_SECRET" not in response.text
        and "HIDDEN_LINEAGE" not in response.text
    )
    assert set(detail["source_system"]) == {
        "id",
        "code",
        "name",
        "source_type",
        "environment",
        "is_active",
    }
    assert detail["data_products"][0]["id"] == ids["product"]
    # Publishing metadata does not grant anonymous edits.
    assert (
        client.patch(
            f"/api/assets/{asset.id}", json={"description": "Denied"}
        ).status_code
        == 401
    )


def test_public_column_inventory_includes_recorded_type_properties(catalogue):
    # Parent overview tables need child properties to show the same type and nullability columns publicly.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert column_type is not None and contains is not None
    definition = AssetAttributeType(
        asset_type_id=column_type.id,
        code="overview_probe",
        name="Recorded type",
        data_type="string",
    )
    column = Asset(name="public_child", asset_type_id=column_type.id)
    db.add_all([definition, column])
    db.flush()
    attribute_service.apply_attribute_values(column, {definition.code: "bigint"}, db)
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=ids["asset"],
            target_asset_id=column.id,
        )
    )
    db.flush()
    response = client.get(
        f"/api/public/assets/{ids['asset']}/relationships",
        params={"target_asset_type_codes": "column"},
    )
    assert response.status_code == 200, response.text
    child = next(
        row["target_asset"]
        for row in response.json()["items"]
        if row["target_asset_id"] == column.id
    )
    assert child["attributes"] == attribute_service.build_attributes(
        column, db
    ).model_dump(mode="json")
    assert (
        next(
            item
            for item in child["attributes"]["items"]
            if item["attribute_type"]["code"] == definition.code
        )["value"]
        == "bigint"
    )


def test_public_document_overview_and_field_evidence_are_readable(catalogue):
    # Collection cards can page through structural evidence, without returning raw observations or scanner internals.
    client, _ids = catalogue
    db = app.dependency_overrides[get_db]()
    types = {row.code: row.id for row in db.scalars(select(AssetType))}
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    collection = Asset(
        name="Public documents",
        asset_type_id=types["collection"],
        metadata_json={"_source_sync": {"properties": {"structure_complete": True}}},
    )
    field = Asset(
        name="public_field",
        asset_type_id=types["field"],
        metadata_json={
            "secret": "HIDDEN",
            "_source_sync": {
                "properties": {
                    "path": ["field"],
                    "declared": {
                        "types": ["string"],
                        "required": True,
                        "credentials": "HIDDEN",
                    },
                    "observed": {
                        "types": ["string"],
                        "occurrences": 2,
                        "sample_size": 2,
                        "raw_values": ["HIDDEN"],
                    },
                }
            },
        },
    )
    db.add_all([collection, field])
    db.flush()
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=collection.id,
            target_asset_id=field.id,
        )
    )
    db.flush()
    detail = client.get(f"/api/public/assets/{collection.id}")
    assert detail.status_code == 200
    assert detail.json()["metadata_json"]["_source_sync"]["properties"][
        "structure_complete"
    ]
    response = client.get(
        f"/api/public/assets/{collection.id}/document-fields", params={"limit": 1}
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    evidence = response.json()["items"][0]["metadata_json"]["_source_sync"][
        "properties"
    ]
    assert evidence["path"] == ["field"]
    assert evidence["declared"] == {"types": ["string"], "required": True}
    assert evidence["observed"]["occurrences"] == 2
    assert "HIDDEN" not in response.text
    assert (
        client.get(
            f"/api/public/assets/{collection.id}/document-fields", params={"offset": 1}
        ).json()["items"]
        == []
    )
    assert (
        client.get(f"/api/public/assets/{field.id}/document-fields").status_code == 422
    )
    assert (
        client.get(
            f"/api/public/assets/{collection.id}/document-fields", params={"limit": 101}
        ).status_code
        == 422
    )
    assert (
        client.get("/api/public/assets/2147483647/document-fields").status_code == 404
    )


def test_overview_metadata_ignores_missing_and_malformed_provenance():
    # Ordinary Assets with no collected display evidence stay valid without synthesizing a document card.
    assert overview_metadata(None) is None
    assert overview_metadata({"_source_sync": []}) is None
    assert overview_metadata({"_source_sync": {"properties": "not-an-object"}}) is None
    assert overview_metadata({"secret": "not-overview-information"}) is None
