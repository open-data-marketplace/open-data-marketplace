"""Real MySQL validates link replacement, visibility, imported properties and concurrency."""

from collections.abc import Iterator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@dataclass
class Catalogue:
    """Catalogue selections share one rollback boundary even when the application commits."""

    db: Session
    actor: User
    reader: User
    model: LogicalDataModel
    entity: LogicalEntity
    attribute: LogicalAttribute
    business: BusinessTerm
    business_attribute: BusinessTerm
    private_business: BusinessTerm
    table: Asset
    column: Asset
    client: TestClient

    def route(self, attribute: bool = False) -> str:
        # Each logical level has its own refreshable layer-link resource.
        return f"/logical-data-models/{self.model.id}/{'attributes' if attribute else 'entities'}/{self.attribute.id if attribute else self.entity.id}/links"


@pytest.fixture
def catalogue() -> Iterator[Catalogue]:
    # Service commits release savepoints inside an outer transaction, never persist test records.
    with engine.connect() as connection:
        outer = connection.begin()
        db = Session(
            connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        suffix = uuid4().hex
        admin = User(
            username=f"link-admin-{suffix}",
            email=f"a-{suffix}@test.invalid",
            password="unused",
            role="admin",
        )
        reader = User(
            username=f"link-reader-{suffix}",
            email=f"r-{suffix}@test.invalid",
            password="unused",
            role="guest",
        )
        db.add_all([admin, reader])
        db.flush()
        domain = Domain(
            name=f"Link domain {suffix}", description="", functional_owner_id=admin.id
        )
        db.add(domain)
        db.flush()
        public = Glossary(
            name=f"Link public {suffix}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=admin.id,
            status="public",
        )
        private = Glossary(
            name=f"Link private {suffix}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=admin.id,
            status="private",
        )
        model = LogicalDataModel(
            name="Imported customer model",
            code=suffix,
            status="published",
            data_domain_id=domain.id,
        )
        entity = LogicalEntity(
            logical_data_model=model,
            name="Customer",
            code="CUSTOMER",
            definition="Imported definition",
            status="published",
        )
        attribute = LogicalAttribute(
            logical_entity=entity,
            name="Customer ID",
            code="CUSTOMER_ID",
            definition="Imported attribute",
            data_type="VARCHAR",
            length=36,
            is_primary_identifier=True,
            is_mandatory=True,
            status="published",
        )
        db.add_all([public, private, model, entity, attribute])
        db.flush()
        business = BusinessTerm(
            glossary_id=public.id,
            business_term_owner_id=admin.id,
            kind="business_object",
            name="Customer business",
            definition="Business definition",
            status="published",
        )
        business_attribute = BusinessTerm(
            glossary_id=public.id,
            business_term_owner_id=admin.id,
            kind="business_attribute",
            name="Customer business ID",
            definition="Business attribute definition",
            status="published",
        )
        private_business = BusinessTerm(
            glossary_id=private.id,
            business_term_owner_id=admin.id,
            kind="business_object",
            name="Private concept",
            definition="Private definition",
            status="published",
        )
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
        assert table_type and column_type
        table = Asset(
            asset_type=table_type,
            name=f"customer_{suffix}",
            external_qualified_name=f"crm.customer_{suffix}",
        )
        column = Asset(
            asset_type=column_type,
            name=f"customer_id_{suffix}",
            external_qualified_name=f"crm.customer_{suffix}.id",
        )
        db.add_all([business, business_attribute, private_business, table, column])
        db.flush()
        db.commit()
        context = Catalogue(
            db,
            admin,
            reader,
            model,
            entity,
            attribute,
            business,
            business_attribute,
            private_business,
            table,
            column,
            TestClient(app),
        )
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: context.actor
        try:
            yield context
        finally:
            app.dependency_overrides.clear()
            db.close()
            outer.rollback()


@pytest.mark.parametrize("attribute", [False, True])
def test_single_link_replacement_clear_and_imported_metadata(
    catalogue: Catalogue, attribute: bool
) -> None:
    # Both levels can replace or clear their selections without changing imported facts.
    c = catalogue
    record = c.attribute if attribute else c.entity
    before = {
        key: getattr(record, key)
        for key in (
            [
                "name",
                "code",
                "definition",
                "data_type",
                "length",
                "is_primary_identifier",
                "is_mandatory",
            ]
            if attribute
            else ["name", "code", "definition"]
        )
    }
    response = c.client.get(c.route(attribute))
    assert response.status_code == 200, response.text
    version = response.json()["row_version"]
    payload = dict(
        row_version=version,
        business_term_id=c.business_attribute.id if attribute else c.business.id,
        asset_id=c.column.id if attribute else c.table.id,
    )
    response = c.client.put(c.route(attribute), json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["business_count"] == body["physical_count"] == 1
    assert body["row_version"] == version + 1
    assert c.client.put(c.route(attribute), json=payload).status_code == 409
    response = c.client.put(
        c.route(attribute),
        json=dict(
            row_version=body["row_version"], business_term_id=None, asset_id=None
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["business_count"] == response.json()["physical_count"] == 0
    c.db.refresh(record)
    assert before == {key: getattr(record, key) for key in before}
    mappings = c.db.scalars(
        select(LogicalAttributeAssetMapping).where(
            LogicalAttributeAssetMapping.logical_attribute_id == c.attribute.id
        )
        if attribute
        else select(LogicalEntityAssetMapping).where(
            LogicalEntityAssetMapping.logical_entity_id == c.entity.id
        )
    ).all()
    assert len(mappings) == 1 and mappings[0].status == "retired"
    # Reselecting the same target reactivates its retained mapping, rather than duplicating it.
    payload["row_version"] = response.json()["row_version"]
    assert c.client.put(c.route(attribute), json=payload).status_code == 200


@pytest.mark.parametrize("attribute", [False, True])
def test_wrong_level_rejection_is_atomic(catalogue: Catalogue, attribute: bool) -> None:
    # A valid Business selection is not persisted if the physical selection is at the wrong level.
    c = catalogue
    version = c.client.get(c.route(attribute)).json()["row_version"]
    payload = dict(
        row_version=version,
        business_term_id=c.business_attribute.id if attribute else c.business.id,
        asset_id=c.table.id if attribute else c.column.id,
    )
    assert c.client.put(c.route(attribute), json=payload).status_code == 422
    assert c.client.get(c.route(attribute)).json()["business_count"] == 0
    payload.update(
        asset_id=c.column.id if attribute else c.table.id,
        business_term_id=c.business.id if attribute else c.business_attribute.id,
    )
    assert c.client.put(c.route(attribute), json=payload).status_code == 422
    assert c.client.get(c.route(attribute)).json()["physical_count"] == 0


def test_legacy_multiple_selections_are_deliberately_replaced(
    catalogue: Catalogue,
) -> None:
    # Legacy many-to-many associations survive until an explicit single-selection save retires the others.
    c = catalogue
    c.db.add_all(
        [
            BusinessObjectLogicalEntityMapping(
                logical_entity_id=c.entity.id,
                business_term_id=c.business.id,
                mapping_type="PARTIAL",
            ),
            BusinessObjectLogicalEntityMapping(
                logical_entity_id=c.entity.id,
                business_term_id=c.private_business.id,
                mapping_type="EXACT",
            ),
        ]
    )
    c.db.flush()
    body = c.client.get(c.route()).json()
    assert body["business_count"] == 2 and body["business"] is None
    response = c.client.put(
        c.route(),
        json=dict(
            row_version=body["row_version"],
            business_term_id=c.business.id,
            asset_id=None,
        ),
    )
    assert response.status_code == 200, response.text
    records = c.db.scalars(
        select(BusinessObjectLogicalEntityMapping).where(
            BusinessObjectLogicalEntityMapping.logical_entity_id == c.entity.id
        )
    ).all()
    assert len(records) == 2
    assert [
        (row.business_term_id, row.mapping_type)
        for row in records
        if row.status == "active"
    ] == [(c.business.id, "PARTIAL")]


def test_permissions_private_targets_and_search_levels(catalogue: Catalogue) -> None:
    # Ownership of the logical model does not grant access to another team's private Collection.
    c = catalogue
    assert (
        c.client.get(c.route().removesuffix("/links")).json()["can_edit_links"] is True
    )
    c.actor = c.reader
    assert (
        c.client.get(c.route().removesuffix("/links")).json()["can_edit_links"] is False
    )
    for method, path in [
        ("GET", c.route()),
        ("GET", c.route() + "/options?layer=business"),
        ("PUT", c.route()),
    ]:
        response = c.client.request(
            method,
            path,
            json=dict(row_version=1, business_term_id=None, asset_id=None)
            if method == "PUT"
            else None,
        )
        assert response.status_code == 403
    domain = Domain(
        name=f"Other ownership {uuid4().hex}",
        description="",
        functional_owner_id=c.reader.id,
    )
    c.db.add(domain)
    c.db.flush()
    c.db.add(
        UserDomainResponsibility(
            user_id=c.reader.id, domain_id=domain.id, role="steward"
        )
    )
    c.db.flush()
    assert c.client.get(c.route()).status_code == 403
    app_domain = ApplicationDomain(
        name=f"App {uuid4().hex}",
        description="",
        application_domain_owner_id=c.reader.id,
    )
    c.db.add(app_domain)
    c.db.flush()
    c.model.application_domain_id = app_domain.id
    c.db.commit()
    assert c.client.get(c.route()).status_code == 200
    body = c.client.get(c.route()).json()
    response = c.client.put(
        c.route(),
        json=dict(
            row_version=body["row_version"],
            business_term_id=c.private_business.id,
            asset_id=c.table.id,
        ),
    )
    assert response.status_code == 422
    choices = c.client.get(c.route() + "/options?layer=business&search=Customer").json()
    assert c.business.id in {row["id"] for row in choices}
    assert c.business_attribute.id not in {row["id"] for row in choices}
    assert c.private_business.id not in {row["id"] for row in choices}
    physical = c.client.get(
        c.route(True) + f"/options?layer=physical&search={c.column.name}"
    ).json()
    assert [row["id"] for row in physical] == [c.column.id]
    # Collection scope shares the same visibility rule as the Business representations it contains.
    collections = c.client.get(c.route() + "/options?layer=collection").json()
    assert c.business.glossary_id in {row["id"] for row in collections}
    assert c.private_business.glossary_id not in {row["id"] for row in collections}
    assert (
        c.client.get(
            c.route() + "/options",
            params=dict(layer="business", collection_id=c.private_business.glossary_id),
        ).status_code
        == 422
    )
    assert (
        c.client.put(
            c.route(),
            json=dict(
                row_version=body["row_version"],
                business_term_id=None,
                asset_id=None,
                collection_id=c.private_business.glossary_id,
            ),
        ).status_code
        == 422
    )
    # Even a model manager must not retire an existing private mapping they could not review.
    c.db.add(
        BusinessObjectLogicalEntityMapping(
            logical_entity_id=c.entity.id, business_term_id=c.private_business.id
        )
    )
    c.db.flush()
    assert c.client.get(c.route()).status_code == 403
    assert (
        c.client.put(
            c.route(),
            json=dict(
                row_version=c.entity.row_version, business_term_id=None, asset_id=None
            ),
        ).status_code
        == 403
    )


def test_publication_membership_and_disabled_actor(catalogue: Catalogue) -> None:
    # Every imported ancestor and the actor's enabled state are rechecked at the write boundary.
    c = catalogue
    assert (
        c.client.get(
            c.route().replace(f"/{c.model.id}/", f"/{c.model.id + 999999}/")
        ).status_code
        == 404
    )
    c.entity.status = "draft"
    c.db.flush()
    assert c.client.get(c.route(True)).status_code == 404
    c.entity.status = "published"
    c.model.status = "draft"
    c.db.flush()
    assert c.client.get(c.route()).status_code == 404
    c.model.status = "published"
    c.db.flush()
    c.actor.is_disabled = True
    c.db.flush()
    assert c.client.get(c.route()).status_code == 403


def test_database_schema_scopes_and_table_only_entity_links(
    catalogue: Catalogue,
) -> None:
    # Same-named containers and direct/shared paths are distinguished by recorded identity.
    from app.assets.model import AssetRelationship, AssetRelationshipType

    c = catalogue
    database_type = c.db.scalar(select(AssetType).where(AssetType.code == "database"))
    schema_type = c.db.scalar(select(AssetType).where(AssetType.code == "schema"))
    view_type = c.db.scalar(select(AssetType).where(AssetType.code == "view"))
    contains = c.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert database_type and schema_type and view_type and contains
    database = Asset(asset_type=database_type, name="Scoped database")
    other_database = Asset(asset_type=database_type, name="Scoped database")
    schema = Asset(asset_type=schema_type, name="core")
    other_schema = Asset(asset_type=schema_type, name="core")
    view = Asset(asset_type=view_type, name="customer_view")
    c.db.add_all([database, other_database, schema, other_schema, view])
    c.db.flush()
    c.db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=parent.id,
                target_asset_id=child.id,
            )
            for parent, child in [
                (database, schema),
                (schema, c.table),
                (database, c.table),
                (c.table, c.column),
                (other_database, other_schema),
                (schema, view),
            ]
        ]
    )
    c.db.commit()
    route = c.route() + "/options"
    # Database-only, Schema-only and combined scopes all reach the exact Table, never the View.
    for query in [
        f"database_id={database.id}",
        f"schema_id={schema.id}",
        f"database_id={database.id}&schema_id={schema.id}",
    ]:
        result = c.client.get(f"{route}?layer=physical&{query}")
        assert result.status_code == 200, result.text
        assert [row["id"] for row in result.json()] == [c.table.id]
    assert (
        c.client.get(f"{route}?layer=physical&database_id={other_database.id}").json()
        == []
    )
    assert [
        row["id"]
        for row in c.client.get(
            f"{route}?layer=schema&database_id={database.id}"
        ).json()
    ] == [schema.id]
    columns = c.client.get(
        c.route(True) + f"/options?layer=physical&schema_id={schema.id}"
    ).json()
    assert [row["id"] for row in columns] == [c.column.id]
    assert (
        c.client.get(
            f"{route}?layer=physical&database_id={database.id}&schema_id={other_schema.id}"
        ).status_code
        == 422
    )
    assert (
        c.client.get(f"{route}?layer=physical&database_id={schema.id}").status_code
        == 422
    )
    assert (
        c.client.get(f"{route}?layer=physical&schema_id={database.id}").status_code
        == 422
    )
    version = c.client.get(c.route()).json()["row_version"]
    payload = dict(
        row_version=version,
        business_term_id=None,
        asset_id=c.table.id,
        database_id=other_database.id,
    )
    assert c.client.put(c.route(), json=payload).status_code == 422
    payload.update(database_id=database.id, schema_id=other_schema.id)
    assert c.client.put(c.route(), json=payload).status_code == 422
    payload.update(schema_id=schema.id, asset_id=view.id)
    assert c.client.put(c.route(), json=payload).status_code == 422
    payload.update(asset_id=c.table.id)
    response = c.client.put(c.route(), json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["database"]["id"] == database.id
    assert response.json()["schema_scope"]["id"] == schema.id
    # Existing View mappings remain editable for an explicit replacement, but cannot be saved again.
    c.db.add(LogicalEntityAssetMapping(logical_entity_id=c.entity.id, asset_id=view.id))
    c.db.commit()
    state = c.client.get(c.route()).json()
    assert state["physical_count"] == 2
    payload.update(row_version=state["row_version"], asset_id=view.id)
    assert c.client.put(c.route(), json=payload).status_code == 422
    payload.update(asset_id=None)
    assert c.client.put(c.route(), json=payload).status_code == 200
    mapping = c.db.scalar(
        select(LogicalEntityAssetMapping).where(
            LogicalEntityAssetMapping.logical_entity_id == c.entity.id,
            LogicalEntityAssetMapping.asset_id == view.id,
        )
    )
    assert mapping is not None
    mapping.status = "active"
    c.db.commit()
    state = c.client.get(c.route()).json()
    assert state["physical"]["kind"] == "view"
    payload.update(row_version=state["row_version"], asset_id=view.id)
    assert c.client.put(c.route(), json=payload).status_code == 422
    payload.update(asset_id=c.table.id)
    assert c.client.put(c.route(), json=payload).status_code == 200


def test_scope_does_not_infer_names_or_follow_other_relationships(
    catalogue: Catalogue,
) -> None:
    # A matching qualified name or a lineage edge is never proof that an Asset belongs to a scope.
    from app.assets.model import AssetRelationship, AssetRelationshipType
    from app.source_systems.model import SourceSystem

    c = catalogue
    database_type = c.db.scalar(select(AssetType).where(AssetType.code == "database"))
    contains = c.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert database_type and contains
    database = Asset(asset_type=database_type, name="crm")
    other_source = SourceSystem(
        code=uuid4().hex, name="Other source", source_type="mysql"
    )
    foreign_database = Asset(
        asset_type=database_type, name="crm", source_system=other_source
    )
    other_relation = AssetRelationshipType(
        code=f"scope-other-{uuid4().hex}", name="Other relationship"
    )
    c.db.add_all([database, foreign_database, other_relation])
    c.db.flush()
    c.db.add(
        AssetRelationship(
            relationship_type_id=other_relation.id,
            source_asset_id=database.id,
            target_asset_id=c.table.id,
        )
    )
    c.db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=foreign_database.id,
            target_asset_id=c.table.id,
        )
    )
    c.db.commit()
    for scope in [database.id, foreign_database.id]:
        assert (
            c.client.get(
                c.route() + f"/options?layer=physical&database_id={scope}"
            ).json()
            == []
        )
    # DISTINCT containment traversal also terminates cycles and returns each matching Asset once.
    c.db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=database.id,
                target_asset_id=c.table.id,
            ),
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=c.table.id,
                target_asset_id=database.id,
            ),
        ]
    )
    c.db.commit()
    response = c.client.get(
        c.route() + f"/options?layer=physical&database_id={database.id}"
    )
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()] == [c.table.id]


@pytest.mark.parametrize("attribute", [False, True])
def test_collection_scope_filters_validates_and_restores(
    catalogue: Catalogue, attribute: bool
) -> None:
    # Collection membership is validated independently of the filtered picker on both logical levels.
    c = catalogue
    target = c.business_attribute if attribute else c.business
    collection_id = target.glossary_id
    other_id = c.private_business.glossary_id
    options = c.client.get(
        c.route(attribute) + "/options", params=dict(layer="collection")
    ).json()
    assert collection_id in {row["id"] for row in options}
    response = c.client.get(
        c.route(attribute) + "/options",
        params=dict(layer="business", collection_id=collection_id),
    )
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == {target.id}
    version = c.client.get(c.route(attribute)).json()["row_version"]
    payload = dict(
        row_version=version,
        business_term_id=target.id,
        asset_id=None,
        collection_id=other_id,
    )
    assert c.client.put(c.route(attribute), json=payload).status_code == 422
    assert c.client.get(c.route(attribute)).json()["row_version"] == version
    payload["collection_id"] = collection_id
    response = c.client.put(c.route(attribute), json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["collection"]["id"] == collection_id
    assert c.client.get(c.route(attribute)).json()["collection"]["id"] == collection_id
    assert (
        c.client.get(
            c.route(attribute) + "/options",
            params=dict(layer="business", collection_id=999999999),
        ).status_code
        == 422
    )
