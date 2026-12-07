"""Seed real discussion walkthrough data only in an isolated *_test database."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.comments.models import Comment
from app.comments.repository import edit_comment, insert_comment
from app.core.database.session import SessionLocal
from app.core.security import read_session_claims
from app.data_products.schemas import DataProductCreate
from app.users.model import User
from scripts.prepare_tags_ui import prepare
from scripts.ui_product_fixtures import create_ui_product


def seed(output: Path) -> None:
    # Reuse the existing safe fixture guard, real sessions, catalogue targets and global Tags.
    prepare(output)
    payload = json.loads(output.read_text())
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as db:
        users: dict[str, User] = {}
        for role, token in payload["sessions"].items():
            claims = read_session_claims(token)
            assert claims is not None
            user = db.get(User, claims.user_id)
            assert user is not None
            users[role] = user
        for role, first, last in (
            ("reader", "Alex", "Morgan"),
            ("steward", "Jane", "Smith"),
            ("lead", "Mark", "de Vries"),
            ("admin", "Emma", "Meijer"),
        ):
            users[role].firstname, users[role].lastname = first, last
        db.flush()

        def add(
            kind: str,
            entity_id: int,
            body: str,
            role: str,
            hours: float,
            parent: Comment | None = None,
        ) -> Comment:
            # Stored times and authors make the rendered conversation representative rather than hardcoded UI content.
            comment = Comment(
                entity_type=kind,
                entity_id=entity_id,
                parent_id=parent.id if parent else None,
                author_id=users[role].id,
                body=body,
                created_at=now - timedelta(hours=hours),
                updated_at=now - timedelta(hours=hours),
            )
            insert_comment(db, comment)
            return comment

        roots = {}
        for kind, identity in payload["targets"].items():
            if kind == "glossary":
                continue
            root = add(
                kind,
                identity,
                "Can we confirm the refresh frequency for this asset?"
                if kind == "data_asset"
                else "Can we confirm how this information is maintained?",
                "reader",
                1,
            )
            reply = add(
                kind,
                identity,
                "Currently refreshed every five minutes.",
                "steward",
                0.7,
                root,
            )
            add(
                kind,
                identity,
                "Thanks! Is that frequency guaranteed by an SLA?",
                "admin",
                0.4,
                reply,
            )
            add(kind, identity, "Is there a data quality SLA available?", "lead", 2)
            long_root = add(
                kind,
                identity,
                "Where can I find the refresh monitoring history?",
                "owner",
                24,
            )
            for number in range(12):
                add(
                    kind,
                    identity,
                    f"Monitoring note {number + 1}: the scheduled checks completed successfully.",
                    "steward",
                    23 - number / 2,
                    long_root,
                )
            edit_comment(
                db,
                long_root.id,
                "Where can I find the refresh monitoring history and service checks?",
                users["owner"].id,
                1,
            )
            roots[kind] = {
                "root": root.id,
                "reply": reply.id,
                "long_root": long_root.id,
            }
        # Seed real contained columns so the Asset capture verifies placement directly below Columns.
        asset = db.get(Asset, payload["targets"]["data_asset"])
        assert asset is not None
        column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
        if column_type is None:
            column_type = AssetType(code="column", name="Column")
            db.add(column_type)
        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        )
        if contains is None:
            contains = AssetRelationshipType(code="contains", name="Contains")
            db.add(contains)
        db.flush()
        properties = {}
        for code, name, data_type in (
            ("data_type", "Data type", "string"),
            ("nullable", "Nullable", "boolean"),
        ):
            attribute = db.scalar(
                select(AssetAttributeType).where(
                    AssetAttributeType.asset_type_id == column_type.id,
                    AssetAttributeType.code == code,
                )
            )
            if attribute is None:
                attribute = AssetAttributeType(
                    asset_type_id=column_type.id,
                    code=code,
                    name=name,
                    data_type=data_type,
                )
                db.add(attribute)
                db.flush()
            properties[code] = attribute
        for name in (
            "customer_id",
            "external_customer_id",
            "first_name",
            "last_name",
            "email_address",
        ):
            column = Asset(
                name=name,
                asset_type_id=column_type.id,
                source_system_id=asset.source_system_id,
                origin="manual",
                external_qualified_name=f"{asset.external_qualified_name}.{name}",
            )
            db.add(column)
            db.flush()
            db.add(
                AssetRelationship(
                    relationship_type_id=contains.id,
                    source_asset_id=asset.id,
                    target_asset_id=column.id,
                )
            )
            db.add(
                AssetAttributeValue(
                    asset_id=column.id,
                    asset_type_id=column_type.id,
                    attribute_type_id=properties["data_type"].id,
                    data_type=properties["data_type"].data_type,
                    value_string="BIGINT" if name == "customer_id" else "STRING",
                )
            )
            db.add(
                AssetAttributeValue(
                    asset_id=column.id,
                    asset_type_id=column_type.id,
                    attribute_type_id=properties["nullable"].id,
                    data_type=properties["nullable"].data_type,
                    value_boolean=name != "customer_id",
                )
            )
        empty = create_ui_product(
            DataProductCreate(
                name="Reference product",
                definition="A product awaiting its first conversation.",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=users["owner"].id,
                domain_id=payload["domain_id"],
                status="build",
                certification_status=False,
            ),
            db,
            users["owner"],
            users["admin"],
        )
        db.add(empty)
        db.flush()
        payload["empty_product_id"] = empty.id
        payload["comments"] = roots
        db.commit()
    # Session credentials remain in the existing private fixture file, outside repository artifacts.
    output.chmod(0o600)
    output.write_text(json.dumps(payload))
    print(f"Comments walkthrough metadata saved to {output}; isolated database only")


if __name__ == "__main__":
    # Run through Python's module entry point so imports follow the server's configured environment.
    seed(Path("/tmp/marketplace-comments-ui.json"))
