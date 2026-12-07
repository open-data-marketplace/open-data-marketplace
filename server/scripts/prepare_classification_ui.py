"""Build isolated real-API fixtures for classification browser validation, never demo data."""

import argparse
import json
from pathlib import Path

from sqlalchemy import select

from scripts.prepare_tags_ui import prepare

# isort: split
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.classifications.model import Classification
from app.classifications.schemas import AssignmentCreate
from app.classifications.service import ClassificationService
from app.core.database.session import SessionLocal
from app.core.security import read_session_claims
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProductBusinessTerm
from app.users.model import User


def build(output: Path, *, discovery: bool = False) -> None:
    # The shared helper rejects production and non-test schemas before creating scoped users or entities.
    prepare(output)
    payload = json.loads(output.read_text())
    with SessionLocal() as db:
        claims = read_session_claims(payload["sessions"]["admin"])
        assert claims is not None
        admin = db.get(User, claims.user_id)
        assert admin is not None
        table = db.get(Asset, payload["targets"]["data_asset"])
        assert table is not None
        types = {row.code: row.id for row in db.scalars(select(AssetType))}
        contains = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        database = Asset(
            name="Customer Analytics",
            description="Customer records governed for analytics and servicing.",
            asset_type_id=types["database"],
            origin="manual",
            source_system_id=table.source_system_id,
        )
        sandbox = Asset(
            name="Research Sandbox",
            description="Exploratory assets without an assigned confidentiality label.",
            asset_type_id=types["database"],
            origin="manual",
            source_system_id=table.source_system_id,
        )
        columns = [
            Asset(
                name=name,
                description=description,
                asset_type_id=types["column"],
                origin="manual",
                source_system_id=table.source_system_id,
            )
            for name, description in (
                ("customer_id", "Governed customer identifier."),
                ("first_name", "Customer given name."),
                ("last_name", "Customer family name."),
                ("email_address", "Contact email address."),
                ("customer_status", "Current customer lifecycle state."),
            )
        ]
        if discovery:
            # A larger isolated conversation-free catalogue exercises real discovery pagination.
            columns.extend(
                Asset(
                    name=name,
                    description=f"Customer governance field for {name.replace('_', ' ')}.",
                    asset_type_id=types["column"],
                    origin="manual",
                    source_system_id=table.source_system_id,
                )
                for name in (
                    "customer_reference",
                    "consent_status",
                    "consent_updated_at",
                    "preferred_language",
                    "contact_preference",
                    "country_code",
                    "residency_status",
                    "customer_segment",
                    "account_status",
                    "registration_date",
                    "verification_status",
                    "verification_date",
                    "communication_channel",
                    "service_region",
                    "retention_date",
                    "relationship_start",
                    "relationship_end",
                    "contact_updated_at",
                    "source_customer_key",
                    "record_valid_from",
                    "record_valid_until",
                )
            )
        db.add_all([database, sandbox, *columns])
        db.flush()
        # Technical metadata makes the existing Columns table representative without changing demo seeds.
        attribute_types = {
            row.code: row
            for row in db.scalars(
                select(AssetAttributeType).where(
                    AssetAttributeType.asset_type_id == types["column"]
                )
            )
        }
        for index, column in enumerate(columns):
            db.add(
                AssetAttributeValue(
                    asset_id=column.id,
                    asset_type_id=types["column"],
                    attribute_type_id=attribute_types["data_type"].id,
                    data_type=attribute_types["data_type"].data_type,
                    value_string="BIGINT" if index == 0 else "STRING",
                )
            )
            db.add(
                AssetAttributeValue(
                    asset_id=column.id,
                    asset_type_id=types["column"],
                    attribute_type_id=attribute_types["nullable"].id,
                    data_type=attribute_types["nullable"].data_type,
                    value_boolean=index != 0,
                )
            )
        db.add(
            AssetRelationship(
                relationship_type_id=contains,
                source_asset_id=database.id,
                target_asset_id=table.id,
            )
        )
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=table.id,
                    target_asset_id=column.id,
                )
                for column in columns
            ]
        )
        cde = CriticalDataElement(
            business_term_id=payload["targets"]["business_term"],
            data_domain_id=payload["domain_id"],
            criticality=Criticality.HIGH,
            justification="Customer identity is essential to reliable servicing and privacy reporting.",
            created_by=admin.id,
        )
        db.add(cde)
        db.add(
            DataProductBusinessTerm(
                data_product_id=payload["targets"]["data_product"],
                business_term_id=payload["targets"]["business_term"],
                state="published",
                created_by_user_id=admin.id,
                updated_by_user_id=admin.id,
            )
        )
        db.commit()
        # Normal checked services create all direct decisions and shared audit receipts.
        levels = {row.code: row.id for row in db.scalars(select(Classification))}
        service = ClassificationService(db, admin)
        for target_type, identity, code in (
            ("DATA_ASSET", database.id, "CONFIDENTIAL"),
            ("DATA_ASSET", table.id, "INTERNAL"),
            ("DATA_ASSET", columns[0].id, "HIGHLY_CONFIDENTIAL"),
            ("DATA_PRODUCT", payload["targets"]["data_product"], "CONFIDENTIAL"),
            ("CRITICAL_DATA_ELEMENT", cde.id, "CONFIDENTIAL"),
            ("TAG", payload["tags"]["GDPR"], "CONFIDENTIAL"),
        ):
            service.assign_classification(
                AssignmentCreate.model_validate(
                    {
                        "target_type": target_type,
                        "target_id": identity,
                        "classification_id": levels[code],
                    }
                )
            )
        if discovery:
            # All four fixed pages receive meaningful data through checked administrator services.
            for kind, identity, code in (
                ("DATA_ASSET", sandbox.id, "PUBLIC"),
                ("TAG", payload["tags"]["AI Ready"], "INTERNAL"),
            ):
                service.assign_classification(
                    AssignmentCreate.model_validate(
                        {
                            "target_type": kind,
                            "target_id": identity,
                            "classification_id": levels[code],
                        }
                    )
                )
        payload["classification"] = {
            "cde": cde.id,
            "database": database.id,
            "table": table.id,
            "columns": [row.id for row in columns],
            "sandbox": sandbox.id,
            "levels": levels,
        }
        output.write_text(json.dumps(payload))
    print(f"Classification UI fixture saved privately to {output}; test schema only")


if __name__ == "__main__":
    # Session tokens stay outside the repository in the existing private fixture file.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("/tmp/classification-ui.json")
    )
    parser.add_argument(
        "--discovery",
        action="store_true",
        help="Include all four levels and a paginated discovery fixture",
    )
    arguments = parser.parse_args()
    build(arguments.output, discovery=arguments.discovery)
