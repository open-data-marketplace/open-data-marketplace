"""Verify application publications and immutable releases over both supported transports."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import yaml
from sqlalchemy import delete, select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.source_systems.model import SourceSystem
from tests.data_products.test_product_publications_mysql import programmatic_catalog
from tests.external_applications.http_contract.support import status

PRODUCT = "/application/data-products/{product_id}"
RELEASE = "/data-products/{product_id}/releases"
OPERATIONS = {
    "GET /application/data-products",
    "POST /application/data-products",
    f"GET {PRODUCT}",
    f"POST {PRODUCT}/validate",
    f"PUT {PRODUCT}",
    "POST /data-product-publication-drafts",
    "POST /data-product-publications",
    "POST /data-product-publications/validate",
    f"GET {RELEASE}",
    f"GET {RELEASE}/{{version}}",
    f"GET {RELEASE}/{{version}}/yaml",
}


def declaration(db, owner, domain, name):
    # Reuse the repository's typed output fixture with a disposable catalogue Table.
    placeholder = DataProduct(
        name=name,
        definition="Reviewed source data",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=owner.id,
        domain_id=domain.id,
        certification_status=False,
    )
    db.add(placeholder)
    db.flush()
    _, table, _, document = programmatic_catalog(
        SimpleNamespace(db=db, products=[placeholder], owner=owner, requester=owner)
    )
    db.get_one(SourceSystem, table.source_system_id).data_domain_id = domain.id
    db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == placeholder.id
        )
    )
    return table, document


def test_product_ownership_publication_and_versions(http_api, api_database, api_owner):
    # Each creation uses its own Table, with ownership acknowledged by a human.
    owner, _, domain, _ = api_owner
    with api_database.begin() as db:
        _, legacy = declaration(db, owner, domain, "Legacy publication")
        table, document = declaration(db, owner, domain, "Modern publication")
    legacy["id"] = str(uuid4())
    token = http_api.credentials["all"].token
    old = http_api.call(
        "POST /data-product-publication-drafts",
        expected=201,
        json={"declaration": legacy, "confirmed": True},
    ).json()
    assert old["ownership_acknowledged"] is False
    status(
        http_api.request(
            "POST",
            f"/data-products/{old['id']}/acknowledge-ownership",
            token=token,
            json={"motivation": "Machine cannot acknowledge"},
        ),
        401,
    )
    status(
        http_api.admin.post(
            f"/data-products/{old['id']}/acknowledge-ownership",
            json={"motivation": "I accept human ownership"},
        ),
        200,
    )
    declaration_yaml = "# Verified application declaration\n" + yaml.safe_dump(
        legacy, sort_keys=False
    )
    legacy_request = {"declaration": declaration_yaml, "data_product_id": old["id"]}
    checked = http_api.call(
        "POST /data-product-publications/validate", json=legacy_request
    ).json()
    assert checked["valid"] and checked["ready_to_publish"]
    release = http_api.call(
        "POST /data-product-publications",
        expected=201,
        json={**legacy_request, "confirmed": True},
    ).json()
    assert release["actor_application_id"] == http_api.credentials["all"].application_id
    assert release["version"] == "1.0.0" and release["actor_user_id"] is None
    legacy_url = f"/data-products/{old['id']}/releases"
    page = http_api.call(f"GET {RELEASE}", path=legacy_url).json()
    assert [row["id"] for row in page["items"]] == [release["id"]]
    original = http_api.call(
        f"GET {RELEASE}/{{version}}", path=legacy_url + "/1.0.0"
    ).json()
    assert original["declaration"] == release["declaration"]
    stored = http_api.call(
        f"GET {RELEASE}/{{version}}/yaml", path=legacy_url + "/1.0.0/yaml"
    ).json()
    assert stored["yaml_text"] == declaration_yaml

    document.pop("id")
    creation = {"declaration": document, "confirmed": True}
    idempotency = {"Idempotency-Key": str(uuid4())}
    result = http_api.call(
        "POST /application/data-products",
        expected=202,
        headers=idempotency,
        json=creation,
    ).json()
    product = result["data_product"]
    assert (
        result["outcome"] == "ownership_pending" and product["current_release"] is None
    )
    assert [item["id"] for item in product["assets"]] == [table.id]
    repeated = http_api.request(
        "POST",
        "/application/data-products",
        token=token,
        headers=idempotency,
        json=creation,
    )
    status(repeated, 202)
    assert repeated.json()["data_product"]["id"] == product["id"]
    status(
        http_api.admin.post(
            f"/data-products/{product['id']}/acknowledge-ownership",
            json={"motivation": "I accept the nominated Product"},
        ),
        200,
    )
    served_path = f"/application/data-products/{product['id']}"
    published = http_api.call(f"GET {PRODUCT}", path=served_path).json()
    assert published["current_published_version"] == "1.0.0"
    assert published["domain_id"] == domain.id
    products = http_api.call(
        "GET /application/data-products", params={"search": "Modern"}
    ).json()
    assert [row["id"] for row in products["items"]] == [product["id"]]
    status(
        http_api.request(
            "GET", served_path, token=http_api.credentials["foreign"].token
        ),
        404,
    )
    patch = deepcopy(document)
    patch["version"] = "1.0.1"
    patch["description"]["purpose"] = "Clarified source purpose"
    update = {"declaration": patch, "expected_current_version": "1.0.0"}
    validation = http_api.call(
        f"POST {PRODUCT}/validate", path=served_path + "/validate", json=update
    ).json()
    assert validation["valid"] and validation["ready_to_publish"]
    accepted = http_api.call(
        f"PUT {PRODUCT}", path=served_path, json={**update, "confirmed": True}
    ).json()
    assert accepted["published_version"] == "1.0.1"
    with api_database() as db:
        versions = db.scalars(
            select(DataProductRelease)
            .where(DataProductRelease.data_product_id == product["id"])
            .order_by(DataProductRelease.id)
        ).all()
        assert [row.version for row in versions] == ["1.0.0", "1.0.1"]
        assert (
            versions[0].declaration["description"]["purpose"]
            != patch["description"]["purpose"]
        )
        assert (
            versions[1].actor_application_id
            == http_api.credentials["all"].application_id
        )
    http_api.complete(OPERATIONS)


def okf_declaration(api_database, owner, domain):
    # Create one retained OKF volume with a named entry point and validated evidence file.
    with api_database.begin() as db:
        table, document = declaration(db, owner, domain, "Dependency knowledge")
        source = db.get_one(SourceSystem, table.source_system_id)
        source.source_type = "unity_catalog"
        kinds = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        contains = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        locator = f"unity_catalog://{source.code}/engineering/models/:volume:knowledge"
        volume = Asset(
            name="knowledge",
            source_system_id=source.id,
            external_qualified_name=locator,
            asset_type_id=kinds["volume"],
            status="active",
        )
        db.add(volume)
        db.flush()
        files = []
        for name in ("index.md", "okf-validation.json"):
            marker = Asset(
                name=name,
                source_system_id=source.id,
                external_qualified_name=f"{locator}/{name}",
                asset_type_id=kinds["file"],
                status="active",
            )
            db.add(marker)
            db.flush()
            files.append(marker)
            db.add(
                AssetRelationship(
                    source_asset_id=volume.id,
                    target_asset_id=marker.id,
                    relationship_type_id=contains,
                )
            )
    document.pop("id")
    document["customProperties"][0]["value"]["data_format"] = "unstructured"
    element = {
        "kind": "volume",
        "qualified_name": locator,
        "format": "okf",
        "entry_point": "index.md",
        "validation_evidence": "okf-validation.json",
    }
    document["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [element]
    return volume, files, document, element


def test_okf_publication_and_bundle_discovery(http_api, api_database, api_owner):
    # A retained OKF bundle carries an entry point and validation evidence through human acceptance.
    owner, _, domain, _ = api_owner
    volume, files, document, element = okf_declaration(api_database, owner, domain)
    request = http_api.call(
        "POST /application/data-products",
        expected=202,
        headers={"Idempotency-Key": str(uuid4())},
        json={"declaration": document, "confirmed": True},
    ).json()
    product = request["data_product"]
    assert request["outcome"] == "ownership_pending"
    assert [item["id"] for item in product["assets"]] == [volume.id]
    status(
        http_api.admin.post(
            f"/data-products/{product['id']}/acknowledge-ownership",
            json={"motivation": "I accept responsibility for the knowledge bundle"},
        ),
        200,
    )
    detail = http_api.call(
        f"GET {PRODUCT}", path=f"/application/data-products/{product['id']}"
    ).json()
    assert detail["current_published_version"] == "1.0.0"
    stored = yaml.safe_load(detail["current_release"]["declaration_yaml"])
    assert stored["outputPorts"][0]["customProperties"][0]["value"]["elements"] == [
        element
    ]
    page = http_api.call(
        "GET /application/assets",
        params={"parent_asset_id": volume.id, "asset_type": "file"},
        caller="asset_reader",
    ).json()
    assert {row["id"]: row["name"] for row in page["items"]} == {
        item.id: item.name for item in files
    }
    with api_database() as db:
        published = db.get_one(DataProduct, product["id"])
        assert (
            published.data_format == "unstructured"
            and published.current_published_version == "1.0.0"
        )
