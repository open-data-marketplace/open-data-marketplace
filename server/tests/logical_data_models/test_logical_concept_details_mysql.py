"""Published detail projections and explicit mappings are verified on isolated PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


def test_detail_contract_visibility_and_paging() -> None:
    # The existing migrated _test database is used transactionally, without resetting shared data.
    with Session(engine) as db:
        suffix = uuid4().hex
        reader = User(
            username=f"detail-reader-{suffix}",
            email=f"reader-{suffix}@test.invalid",
            password="unused",
            role="guest",
        )
        owner = User(
            username=f"detail-owner-{suffix}",
            email=f"owner-{suffix}@test.invalid",
            password="unused",
            role="guest",
        )
        db.add_all([reader, owner])
        db.flush()
        domain = Domain(
            name=f"Detail {suffix}", description="", functional_owner_id=owner.id
        )
        db.add(domain)
        db.flush()
        public = Glossary(
            name=f"Public {suffix}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=owner.id,
            status="public",
        )
        private = Glossary(
            name=f"Private {suffix}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=owner.id,
            status="private",
        )
        model = LogicalDataModel(
            name="Customer model",
            code=suffix,
            status="published",
            version="1.0",
            data_domain_id=domain.id,
        )
        entity = LogicalEntity(
            logical_data_model=model,
            name="Customer",
            code="CUSTOMER",
            definition="Customer definition",
            status="published",
        )
        declared = LogicalDataType(
            logical_data_model=model,
            name="Identifier",
            code="IDENTIFIER",
            status="draft",
        )
        attribute = LogicalAttribute(
            logical_entity=entity,
            logical_data_type=declared,
            name="Customer identifier",
            code="CUSTOMER_ID",
            status="published",
            data_type="DECIMAL",
            precision=12,
            scale=0,
            is_primary_identifier=True,
            is_foreign_identifier=True,
            is_mandatory=True,
            is_functionally_mandatory=False,
            is_personal_data=True,
        )
        draft = LogicalAttribute(
            logical_entity=entity, name="Draft", code="DRAFT", status="draft"
        )
        db.add_all([public, private, model, entity, attribute, draft])
        db.flush()
        # Private, retired and wrong-level associations must never inflate readable mappings.
        terms = [
            BusinessTerm(
                glossary_id=public.id,
                business_term_owner_id=owner.id,
                kind="business_object",
                name=f"Customer {i:02}",
                definition="Definition",
                status="published",
            )
            for i in range(12)
        ]
        hidden = BusinessTerm(
            glossary_id=private.id,
            business_term_owner_id=owner.id,
            kind="business_object",
            name="Hidden",
            definition="Private",
            status="published",
        )
        retired = BusinessTerm(
            glossary_id=public.id,
            business_term_owner_id=owner.id,
            kind="business_object",
            name="Retired mapping",
            definition="Definition",
            status="published",
        )
        business_attribute = BusinessTerm(
            glossary_id=public.id,
            business_term_owner_id=owner.id,
            kind="business_attribute",
            name="Customer identifier",
            definition="Definition",
            status="published",
        )
        db.add_all([*terms, hidden, retired, business_attribute])
        db.flush()
        db.add_all(
            [
                BusinessObjectLogicalEntityMapping(
                    business_term_id=term.id,
                    logical_entity_id=entity.id,
                    mapping_type="EXACT",
                )
                for term in [*terms, hidden, business_attribute]
            ]
        )
        db.add(
            BusinessObjectLogicalEntityMapping(
                business_term_id=retired.id,
                logical_entity_id=entity.id,
                status="retired",
            )
        )
        db.add(
            BusinessAttributeLogicalAttributeMapping(
                business_term_id=business_attribute.id,
                logical_attribute_id=attribute.id,
                mapping_type="EXACT",
            )
        )
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
        assert table_type is not None and column_type is not None
        table = Asset(name="customer_master", asset_type=table_type)
        column = Asset(
            name="customer_id",
            external_qualified_name="crm.customer_master.customer_id",
            asset_type=column_type,
        )
        db.add_all([table, column])
        db.flush()
        db.add_all(
            [
                LogicalEntityAssetMapping(
                    logical_entity_id=entity.id, asset_id=table.id, mapping_type="EXACT"
                ),
                LogicalEntityAssetMapping(
                    logical_entity_id=entity.id, asset_id=column.id
                ),
                LogicalAttributeAssetMapping(
                    logical_attribute_id=attribute.id,
                    asset_id=column.id,
                    mapping_type="EXACT",
                ),
            ]
        )
        db.flush()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: reader
        try:
            client = TestClient(app)
            root = f"/logical-data-models/{model.id}"
            response = client.get(f"{root}/entities/{entity.id}")
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["attribute_count"] == 1
            assert (
                body["primary_identifier_attribute_count"]
                == body["foreign_identifier_attribute_count"]
                == 1
            )
            assert body["business_mappings"]["total"] == 12
            assert len(body["business_mappings"]["items"]) == 10
            assert body["model"]["data_domain"]["id"] == domain.id
            assert body["physical_mappings"]["total"] == 1
            assert body["created_at"] and body["updated_at"]
            second = client.get(
                f"{root}/entities/{entity.id}?business_offset=10"
            ).json()
            assert len(second["business_mappings"]["items"]) == 2
            assert not {i["id"] for i in body["business_mappings"]["items"]} & {
                i["id"] for i in second["business_mappings"]["items"]
            }
            response = client.get(f"{root}/attributes/{attribute.id}")
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["logical_data_type"] is None
            assert body["scale"] == 0 and body["display_type"] == "DECIMAL(12,0)"
            assert body["is_primary_identifier"] and body["is_foreign_identifier"]
            assert body["is_mandatory"] and not body["is_functionally_mandatory"]
            assert body["business_mappings"]["items"][0]["id"] == business_attribute.id
            assert (
                body["physical_mappings"]["items"][0]["qualified_name"]
                == "crm.customer_master.customer_id"
            )
            assert client.get(f"{root}/attributes/{draft.id}").status_code == 404
            assert (
                client.get(
                    f"/logical-data-models/{model.id + 999}/entities/{entity.id}"
                ).status_code
                == 404
            )
            # Publication of every ancestor remains necessary for both detail destinations.
            for record in [entity, model]:
                record.status = "draft"
                db.flush()
                assert (
                    client.get(f"{root}/attributes/{attribute.id}").status_code == 404
                )
                assert client.get(f"{root}/entities/{entity.id}").status_code == 404
                record.status = "published"
                db.flush()
        finally:
            app.dependency_overrides.clear()
            db.rollback()
