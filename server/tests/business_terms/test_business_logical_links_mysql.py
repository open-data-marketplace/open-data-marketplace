"""Both editing directions maintain one canonical representation on isolated PostgreSQL."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.application_domains.model import ApplicationDomain
from app.core.database.session import engine
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalDataModel,
)
from app.users.domain_responsibility import UserDomainResponsibility
from tests.logical_data_models.test_logical_links_mysql import Catalogue
from tests.logical_data_models.test_logical_links_mysql import catalogue as catalogue

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


def _route(c: Catalogue, attribute: bool) -> str:
    # Both business kinds share stable Term URLs while preserving logical level.
    return f"/business-terms/{c.business_attribute.id if attribute else c.business.id}/logical-link"


@pytest.mark.parametrize("attribute", [False, True])
def test_bidirectional_link_save_clear_reactivation_and_conflicts(
    catalogue: Catalogue, attribute: bool
) -> None:
    # Top-down writes must be visible bottom-up, keep physical links intact and invalidate stale reverse editors.
    c = catalogue
    route = _route(c, attribute)
    term = c.business_attribute if attribute else c.business
    logical = c.attribute if attribute else c.entity
    initial = c.client.get(route)
    assert initial.status_code == 200, initial.text
    reverse = c.client.get(c.route(attribute)).json()
    response = c.client.put(
        route,
        json=dict(
            version=initial.json()["version"],
            logical_concept_id=logical.id,
            logical_model_id=c.model.id,
        ),
    )
    assert response.status_code == 200, response.text
    current = response.json()
    assert current["logical"]["id"] == logical.id
    assert current["model"]["id"] == c.model.id
    reverse_new = c.client.get(c.route(attribute)).json()
    assert reverse_new["business"]["id"] == term.id
    assert reverse_new["row_version"] > reverse["row_version"]
    assert reverse_new["physical"] == reverse["physical"]
    assert (
        c.client.put(
            c.route(attribute),
            json=dict(
                row_version=reverse["row_version"], business_term_id=None, asset_id=None
            ),
        ).status_code
        == 409
    )
    assert (
        c.client.put(
            route, json=dict(version=initial.json()["version"], logical_concept_id=None)
        ).status_code
        == 409
    )
    mapping = (
        BusinessAttributeLogicalAttributeMapping
        if attribute
        else BusinessObjectLogicalEntityMapping
    )
    row = c.db.scalar(select(mapping).where(mapping.business_term_id == term.id))
    assert row is not None
    row.mapping_type = "EXACT"
    c.db.commit()
    current = c.client.get(route).json()
    response = c.client.put(
        route, json=dict(version=current["version"], logical_concept_id=None)
    )
    assert response.status_code == 200, response.text
    assert c.client.get(c.route(attribute)).json()["business"] is None
    c.db.refresh(row)
    assert row.status == "retired"
    response = c.client.put(
        route,
        json=dict(version=response.json()["version"], logical_concept_id=logical.id),
    )
    assert response.status_code == 200, response.text
    c.db.refresh(row)
    assert row.status == "active" and row.mapping_type == "EXACT"
    # A bottom-up change invalidates a previously loaded business-side snapshot too.
    saved = response.json()
    reverse = c.client.get(c.route(attribute)).json()
    response = c.client.put(
        c.route(attribute),
        json=dict(
            row_version=reverse["row_version"],
            business_term_id=None,
            asset_id=reverse["physical"]["id"] if reverse["physical"] else None,
        ),
    )
    assert response.status_code == 200, response.text
    assert c.client.get(route).json()["logical_count"] == 0
    assert (
        c.client.put(
            route, json=dict(version=saved["version"], logical_concept_id=logical.id)
        ).status_code
        == 409
    )


@pytest.mark.parametrize("attribute", [False, True])
def test_model_scope_kind_publication_and_occupied_target(
    catalogue: Catalogue, attribute: bool
) -> None:
    # The server rejects forged targets outside the selected model and never displaces another business link.
    c = catalogue
    route = _route(c, attribute)
    target = c.attribute if attribute else c.entity
    other = LogicalDataModel(
        name="Other model",
        code=f"OTHER_{uuid4().hex}",
        data_domain_id=c.model.data_domain_id,
        status="published",
    )
    c.db.add(other)
    c.db.commit()
    options = c.client.get(
        route + "/options", params=dict(layer="logical", model_id=c.model.id)
    ).json()
    assert [row["id"] for row in options] == [target.id]
    assert {row["kind"] for row in options} == {
        "logical_attribute" if attribute else "logical_entity"
    }
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=other.id)
        ).json()
        == []
    )
    version = c.client.get(route).json()["version"]
    assert (
        c.client.put(
            route,
            json=dict(
                version=version, logical_concept_id=target.id, logical_model_id=other.id
            ),
        ).status_code
        == 422
    )
    assert c.client.get(route).json()["version"] == version
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=999999999)
        ).status_code
        == 422
    )
    target.status = "draft"
    c.db.commit()
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=c.model.id)
        ).json()
        == []
    )
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=target.id)
        ).status_code
        == 422
    )
    target.status = "published"
    other.status = "draft"
    c.db.commit()
    assert (
        c.client.get(
            route + "/options", params=dict(layer="logical", model_id=other.id)
        ).status_code
        == 422
    )
    if not attribute:
        c.db.add(
            BusinessObjectLogicalEntityMapping(
                business_term_id=c.private_business.id, logical_entity_id=target.id
            )
        )
        c.db.commit()
        assert (
            c.client.get(
                route + "/options", params=dict(layer="logical", model_id=c.model.id)
            ).json()
            == []
        )
        assert (
            c.client.put(
                route, json=dict(version=version, logical_concept_id=target.id)
            ).status_code
            == 422
        )
        assert c.client.get(c.route()).json()["business"]["id"] == c.private_business.id


def test_business_governance_authority_and_general_terms(catalogue: Catalogue) -> None:
    # Authority belongs to the business editor's accountable team; unrelated readers cannot write links.
    c = catalogue
    c.actor = c.reader
    route = _route(c, False)
    for path in [
        route,
        route + "/options?layer=model",
        route + "/options?layer=logical",
    ]:
        assert c.client.get(path).status_code == 403
    assert (
        c.client.put(
            route, json=dict(version="0" * 64, logical_concept_id=c.entity.id)
        ).status_code
        == 403
    )
    c.business.business_term_owner_id = c.reader.id
    c.db.commit()
    assert c.client.get(route).status_code == 403
    # Business domain responsibility grants edit authority independently of the model's Application Domain.
    app_domain = ApplicationDomain(
        name=f"Logical mapping {uuid4().hex}",
        description="",
        application_domain_owner_id=c.private_business.business_term_owner_id,
    )
    c.db.add(app_domain)
    c.db.flush()
    c.model.data_domain_id = None
    c.model.application_domain_id = app_domain.id
    glossary = c.db.get(Glossary, c.business.glossary_id)
    assert glossary is not None
    c.db.add(
        UserDomainResponsibility(
            user_id=c.reader.id, domain_id=glossary.domain_id, role="steward"
        )
    )
    c.db.commit()
    assert c.client.get(c.route()).status_code == 403
    version = c.client.get(route).json()["version"]
    assert (
        c.client.put(
            route, json=dict(version=version, logical_concept_id=c.entity.id)
        ).status_code
        == 200
    )
    c.business.kind = "business_term"
    c.db.commit()
    assert c.client.get(route).status_code == 422
