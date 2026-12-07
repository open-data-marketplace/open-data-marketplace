"""Public classification explanations disclose catalogue metadata, never unpublished sources."""

from datetime import datetime

from sqlalchemy import event, select

from app.assets.model import Asset
from app.classifications.definitions import ClassificationTargetType
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import TargetReference
from app.core.database.session import get_db
from app.critical_data_elements.enums import CDEStatus
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProductAsset, DataProductBusinessTerm
from app.discovery.classifications import public_effective_classifications
from app.discovery.visibility import PublicVisibility
from app.main import app
from app.tags.models import Tag, TagAssignment
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.core.test_access_modes_mysql import pytestmark as pytestmark

BASE = "/api/public/classifications/effective/batch"


def test_private_glossary_cde_stays_hidden_without_lowering_classification(catalogue):
    # Even an approved CDE remains private when its Business Term belongs to a private Glossary.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    source = CriticalDataElement(
        business_term_id=ids["private_term"],
        criticality="HIGH",
        justification="Private source",
        status=CDEStatus.APPROVED,
        approved_by=ids["user"],
        approved_at=datetime.now(),
        created_by=ids["user"],
    )
    db.add(source)
    db.flush()
    high = db.scalar(
        select(Classification).where(Classification.code == "HIGHLY_CONFIDENTIAL")
    )
    assert high is not None
    db.add_all(
        [
            DataProductBusinessTerm(
                data_product_id=ids["product"],
                business_term_id=ids["private_term"],
                state="published",
                created_by_user_id=ids["user"],
                updated_by_user_id=ids["user"],
            ),
            ClassificationAssignment(
                target_type="CRITICAL_DATA_ELEMENT",
                target_id=source.id,
                classification_id=high.id,
                created_by=ids["user"],
            ),
        ]
    )
    db.flush()
    response = client.post(
        BASE,
        json={
            "targets": [
                {"target_type": "DATA_ASSET", "target_id": ids["asset"]},
                {"target_type": "CRITICAL_DATA_ELEMENT", "target_id": source.id},
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert len(response.json()) == 1
    result = response.json()[0]
    assert result["effective_classification"]["code"] == "HIGHLY_CONFIDENTIAL"
    assert result["sources_redacted"] and result["inherited_from"] == []
    assert "HIDDEN_PRIVATE" not in response.text


def test_public_batch_query_count_does_not_grow_per_asset(catalogue):
    # Ten and one hundred independent Assets share bulk public projections and classification resolution.
    _client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    original = db.get(Asset, ids["asset"])
    assert original is not None
    assets = [
        Asset(name=f"Public batch asset {index}", asset_type_id=original.asset_type_id)
        for index in range(100)
    ]
    db.add_all(assets)
    db.flush()
    queries = []
    counts = []
    connection = db.connection()

    def count(_connection, _cursor, statement, _parameters, _context, _many):
        # Record only reads performed by the resolver, excluding setup and teardown.
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            queries.append(statement)

    event.listen(connection, "before_cursor_execute", count)
    try:
        for size in (10, 100):
            queries.clear()
            targets = [
                TargetReference(
                    target_type=ClassificationTargetType.DATA_ASSET, target_id=asset.id
                )
                for asset in assets[:size]
            ]
            results = public_effective_classifications(db, targets, PublicVisibility())
            assert len(results) == size
            assert all(not result.sources_redacted for result in results)
            counts.append(len(queries))
        assert counts[0] == counts[1]
        assert counts[1] < 10
    finally:
        event.remove(connection, "before_cursor_execute", count)


def test_public_winning_sources_and_paths_include_published_cde_names(catalogue):
    # Public CDE, Product and Tag origins remain navigable even when the Term has an unpublished working name.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    db.add(
        DataProductBusinessTerm(
            data_product_id=ids["product"],
            business_term_id=ids["term"],
            state="published",
            created_by_user_id=ids["user"],
            updated_by_user_id=ids["user"],
        )
    )
    db.flush()
    target = {"target_type": "DATA_ASSET", "target_id": ids["asset"]}
    response = client.post(
        BASE,
        json={
            "targets": [
                target,
                {"target_type": "DATA_PRODUCT", "target_id": ids["product"]},
                {"target_type": "CRITICAL_DATA_ELEMENT", "target_id": ids["cde"]},
                {"target_type": "TAG", "target_id": ids["tag"]},
            ]
        },
    )
    assert response.status_code == 200, response.text
    asset, product, cde, tag = response.json()
    assert asset["effective_classification"] == {"code": "PUBLIC", "rank": 1}
    assert asset["is_inherited"] and not asset["sources_redacted"]
    origins = {
        (source["target_type"], source["target_id"]): source
        for source in asset["inherited_from"]
    }
    assert set(origins) == {
        ("DATA_PRODUCT", ids["product"]),
        ("CRITICAL_DATA_ELEMENT", ids["cde"]),
        ("TAG", ids["tag"]),
    }
    assert (
        origins[("CRITICAL_DATA_ELEMENT", ids["cde"])]["target_name"]
        == "Customer profile"
    )
    assert origins[("TAG", ids["tag"])]["path"][-1]["target_id"] == ids["asset"]
    assert origins[("DATA_PRODUCT", ids["product"])]["path"] == [
        {
            "target_type": "DATA_PRODUCT",
            "target_id": ids["product"],
            "target_name": "Public customer data product",
            "asset_type": None,
        },
        {**target, "target_name": "Public customer table", "asset_type": "table"},
    ]
    assert product["is_inherited"] and not product["sources_redacted"]
    assert not cde["is_inherited"] and not tag["is_inherited"]
    assert all(item["direct_assignment_id"] is None for item in response.json())
    assert "HIDDEN_WORKING" not in response.text
    assert "HIDDEN_CONNECTOR" not in response.text

    # An unreadable winning source still governs the level without disclosing its identity or losing readable ties.
    designation = db.get(CriticalDataElement, ids["cde"])
    assert designation is not None
    designation.status = CDEStatus.PROPOSED
    designation.approved_by = None
    designation.approved_at = None
    db.flush()
    mixed = client.post(BASE, json={"targets": [target]}).json()[0]
    assert mixed["sources_redacted"]
    assert {source["target_type"] for source in mixed["inherited_from"]} == {
        "DATA_PRODUCT",
        "TAG",
    }
    hidden_request = client.post(
        BASE,
        json={
            "targets": [
                {"target_type": "CRITICAL_DATA_ELEMENT", "target_id": ids["cde"]}
            ]
        },
    )
    assert hidden_request.json() == []
    high = db.scalar(
        select(Classification).where(Classification.code == "HIGHLY_CONFIDENTIAL")
    )
    assignment = db.scalar(
        select(ClassificationAssignment).where(
            ClassificationAssignment.target_type == "CRITICAL_DATA_ELEMENT",
            ClassificationAssignment.target_id == ids["cde"],
        )
    )
    assert assignment is not None and high is not None
    assignment.classification_id = high.id
    db.flush()
    hidden = client.post(BASE, json={"targets": [target]}).json()[0]
    assert hidden["effective_classification"]["code"] == "HIGHLY_CONFIDENTIAL"
    assert hidden["sources_redacted"] and hidden["inherited_from"] == []


def test_public_origin_through_unpublished_product_remains_hidden(catalogue):
    # A public Tag cannot reveal an unpublished intermediate Product through its inheritance path.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    original = db.get(Asset, ids["asset"])
    assert original is not None
    asset = Asset(
        name="Asset used by an unpublished Product",
        asset_type_id=original.asset_type_id,
    )
    tag = Tag(name="Public origin on private path", slug=f"private-path-{ids['user']}")
    db.add_all([asset, tag])
    db.flush()
    high = db.scalar(
        select(Classification).where(Classification.code == "HIGHLY_CONFIDENTIAL")
    )
    assert high is not None
    db.add_all(
        [
            TagAssignment(
                tag_id=tag.id,
                entity_type="data_product",
                entity_id=ids["draft_product"],
                assigned_by=ids["user"],
            ),
            ClassificationAssignment(
                target_type="TAG",
                target_id=tag.id,
                classification_id=high.id,
                created_by=ids["user"],
            ),
            DataProductAsset(data_product_id=ids["draft_product"], asset_id=asset.id),
        ]
    )
    db.flush()
    response = client.post(
        BASE,
        json={
            "targets": [
                {"target_type": "DATA_ASSET", "target_id": asset.id},
                {"target_type": "TAG", "target_id": tag.id},
                {"target_type": "DATA_PRODUCT", "target_id": ids["draft_product"]},
            ]
        },
    )
    assert response.status_code == 200, response.text
    asset, direct_tag = response.json()
    assert asset["effective_classification"]["code"] == "HIGHLY_CONFIDENTIAL"
    assert asset["sources_redacted"] and asset["inherited_from"] == []
    assert not direct_tag["sources_redacted"]
    assert "HIDDEN_DRAFT_PRODUCT" not in response.text


def test_public_unclassified_direct_and_invalid_targets_have_no_false_redaction(
    catalogue,
):
    # A missing inheritance path is ordinary metadata, not an indication of hidden source access.
    client, ids = catalogue
    db = app.dependency_overrides[get_db]()
    original = db.get(Asset, ids["asset"])
    assert original is not None
    plain = Asset(name="No classification source", asset_type_id=original.asset_type_id)
    db.add(plain)
    db.flush()
    response = client.post(
        BASE,
        json={
            "targets": [
                {"target_type": "DATA_ASSET", "target_id": plain.id},
                {"target_type": "TAG", "target_id": ids["tag"]},
                {"target_type": "DATA_ASSET", "target_id": 2**62},
            ]
        },
    )
    assert response.status_code == 200, response.text
    unclassified, direct = response.json()
    assert unclassified["effective_classification"] == {
        "code": "UNCLASSIFIED",
        "rank": None,
    }
    assert direct["direct_classification"] == {"code": "PUBLIC", "rank": 1}
    assert all(
        not item["sources_redacted"]
        and not item["is_inherited"]
        and item["inherited_from"] == []
        for item in response.json()
    )
    assert client.post(BASE, json={"targets": []}).status_code == 422
    assert (
        client.post(
            BASE,
            json={
                "targets": [{"target_type": "DATA_ASSET", "target_id": plain.id}] * 101
            },
        ).status_code
        == 422
    )
