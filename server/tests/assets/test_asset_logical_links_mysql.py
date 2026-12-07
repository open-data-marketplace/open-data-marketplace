"""Asset-side and logical-side edits share physical mapping records on isolated PostgreSQL."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset, AssetType
from app.core.database.session import engine
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems.model import SourceSystem
from tests.logical_data_models.test_logical_links_mysql import Catalogue
from tests.logical_data_models.test_logical_links_mysql import catalogue as catalogue

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


def _route(c: Catalogue, attribute: bool = False) -> str:
    # Tables and Columns share the Asset edit resource while retaining distinct logical levels.
    return f"/data-assets/{c.column.id if attribute else c.table.id}/logical-link"


@pytest.mark.parametrize("attribute", [False, True])
def test_bidirectional_save_clear_history_and_stale_edits(
    catalogue: Catalogue, attribute: bool
) -> None:
    # An Asset-side save updates the reverse logical editor, preserves business mappings and invalidates stale physical selections.
    c = catalogue
    asset = c.column if attribute else c.table
    concept = c.attribute if attribute else c.entity
    term = c.business_attribute if attribute else c.business
    c.db.add(
        BusinessAttributeLogicalAttributeMapping(
            business_term_id=term.id, logical_attribute_id=concept.id
        )
        if attribute
        else BusinessObjectLogicalEntityMapping(
            business_term_id=term.id, logical_entity_id=concept.id
        )
    )
    c.db.commit()
    initial = c.client.get(_route(c, attribute))
    assert initial.status_code == 200, initial.text
    reverse = c.client.get(c.route(attribute)).json()
    before = (asset.name, asset.description, asset.data_owner_id)
    payload = dict(
        version=initial.json()["version"],
        logical_concept_id=concept.id,
        logical_model_id=c.model.id,
    )
    response = c.client.put(_route(c, attribute), json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["logical"]["id"] == concept.id
    assert response.json()["model"]["id"] == c.model.id
    current = c.client.get(c.route(attribute)).json()
    assert current["physical"]["id"] == asset.id
    assert current["business"] == reverse["business"]
    assert current["row_version"] > reverse["row_version"]
    assert (
        c.client.put(
            c.route(attribute),
            json=dict(
                row_version=reverse["row_version"],
                business_term_id=term.id,
                asset_id=None,
            ),
        ).status_code
        == 409
    )
    assert c.client.put(_route(c, attribute), json=payload).status_code == 409
    mapping = LogicalAttributeAssetMapping if attribute else LogicalEntityAssetMapping
    row = c.db.scalar(select(mapping).where(mapping.asset_id == asset.id))
    assert row is not None
    row.mapping_type = "EXACT"
    c.db.commit()
    current = c.client.get(_route(c, attribute)).json()
    response = c.client.put(
        _route(c, attribute),
        json=dict(version=current["version"], logical_concept_id=None),
    )
    assert response.status_code == 200, response.text
    c.db.refresh(row)
    assert row.status == "retired"
    assert c.client.get(c.route(attribute)).json()["physical"] is None
    response = c.client.put(
        _route(c, attribute),
        json=dict(version=response.json()["version"], logical_concept_id=concept.id),
    )
    assert response.status_code == 200, response.text
    c.db.refresh(row)
    assert row.status == "active" and row.mapping_type == "EXACT"
    saved = response.json()
    reverse = c.client.get(c.route(attribute)).json()
    assert (
        c.client.put(
            c.route(attribute),
            json=dict(
                row_version=reverse["row_version"],
                business_term_id=term.id,
                asset_id=None,
            ),
        ).status_code
        == 200
    )
    assert c.client.get(_route(c, attribute)).json()["logical_count"] == 0
    assert (
        c.client.put(
            _route(c, attribute),
            json=dict(version=saved["version"], logical_concept_id=concept.id),
        ).status_code
        == 409
    )
    c.db.refresh(asset)
    assert (asset.name, asset.description, asset.data_owner_id) == before


@pytest.mark.parametrize("attribute", [False, True])
def test_scope_publication_occupied_targets_and_legacy_review(
    catalogue: Catalogue, attribute: bool
) -> None:
    # Scope and subtype rules are server contracts; another Asset's implementation is never displaced.
    c = catalogue
    asset = c.column if attribute else c.table
    concept = c.attribute if attribute else c.entity
    route = _route(c, attribute)
    other = LogicalDataModel(
        name="Other logical model",
        code=uuid4().hex,
        data_domain_id=c.model.data_domain_id,
        status="published",
    )
    c.db.add(other)
    c.db.commit()
    version = c.client.get(route).json()["version"]
    options = c.client.get(
        route + "/options", params=dict(layer="logical", model_id=c.model.id)
    ).json()
    assert [row["id"] for row in options] == [concept.id]
    assert {row["kind"] for row in options} == {
        "logical_attribute" if attribute else "logical_entity"
    }
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=other.id)
        ).json()
        == []
    )
    assert (
        c.client.put(
            route,
            json=dict(
                version=version,
                logical_concept_id=concept.id,
                logical_model_id=other.id,
            ),
        ).status_code
        == 422
    )
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=999999999)
        ).status_code
        == 422
    )
    concept.status = "draft"
    c.db.commit()
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=c.model.id)
        ).json()
        == []
    )
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=concept.id)
        ).status_code
        == 422
    )
    concept.status = "published"
    other.status = "draft"
    c.db.commit()
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=other.id)
        ).status_code
        == 422
    )
    second = Asset(
        asset_type_id=asset.asset_type_id,
        name="Other physical implementation",
        origin="manual",
    )
    c.db.add(second)
    c.db.flush()
    mapping = (
        LogicalAttributeAssetMapping(
            asset_id=second.id, logical_attribute_id=concept.id
        )
        if attribute
        else LogicalEntityAssetMapping(asset_id=second.id, logical_entity_id=concept.id)
    )
    c.db.add(mapping)
    c.db.commit()
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=c.model.id)
        ).json()
        == []
    )
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=concept.id)
        ).status_code
        == 422
    )
    assert c.client.get(c.route(attribute)).json()["physical"]["id"] == second.id
    # Multiple legacy links are reviewed explicitly and retain retired rows after a deliberate removal.
    mapping.asset_id = asset.id
    extra_entity = LogicalEntity(
        logical_data_model_id=c.model.id,
        name="Another Entity",
        code=uuid4().hex,
        status="published",
    )
    c.db.add(extra_entity)
    c.db.flush()
    if attribute:
        extra = LogicalAttribute(
            logical_entity_id=extra_entity.id,
            name="Another Attribute",
            code=uuid4().hex,
            status="published",
        )
        c.db.add(extra)
        c.db.flush()
        c.db.add(
            LogicalAttributeAssetMapping(
                asset_id=asset.id, logical_attribute_id=extra.id
            )
        )
    else:
        c.db.add(
            LogicalEntityAssetMapping(
                asset_id=asset.id, logical_entity_id=extra_entity.id
            )
        )
    c.db.commit()
    legacy = c.client.get(route).json()
    assert legacy["logical_count"] == 2 and legacy["logical"] is None
    response = c.client.put(
        route, json=dict(version=legacy["version"], logical_concept_id=None)
    )
    assert response.status_code == 200, response.text
    assert response.json()["logical_count"] == 0


def test_custody_rechecks_and_unsupported_asset_types(catalogue: Catalogue) -> None:
    # Asset ownership labels cannot substitute for live inherited Source System custody.
    c = catalogue
    domain = ApplicationDomain(
        name=f"Asset links {uuid4().hex}",
        description="",
        application_domain_owner_id=c.actor.id,
    )
    c.db.add(domain)
    c.db.flush()
    source = SourceSystem(
        code=uuid4().hex,
        name="Link source",
        source_type="mysql",
        application_domain_id=domain.id,
    )
    c.db.add(source)
    c.db.flush()
    c.table.source_system_id = source.id
    c.db.commit()
    c.actor = c.reader
    for suffix in ["", "/options?layer=model", "/options?layer=logical"]:
        assert c.client.get(_route(c) + suffix).status_code == 403
    assert (
        c.client.put(
            _route(c), json=dict(version="0" * 64, logical_concept_id=c.entity.id)
        ).status_code
        == 403
    )
    responsibility = UserApplicationDomainResponsibility(
        user_id=c.reader.id, application_domain_id=domain.id, role="data_custodian"
    )
    c.db.add(responsibility)
    c.db.commit()
    assert c.client.get(c.route()).status_code == 403
    initial = c.client.get(_route(c)).json()
    assert (
        c.client.put(
            _route(c),
            json=dict(version=initial["version"], logical_concept_id=c.entity.id),
        ).status_code
        == 200
    )
    c.db.delete(responsibility)
    c.db.commit()
    assert c.client.get(_route(c)).status_code == 403
    admin = c.db.get(type(c.reader), c.private_business.business_term_owner_id)
    assert admin is not None
    c.actor = admin
    view_type = c.db.scalar(select(AssetType).where(AssetType.code == "view"))
    assert view_type is not None
    c.table.asset_type_id = view_type.id
    c.db.commit()
    assert c.client.get(_route(c)).status_code == 422
