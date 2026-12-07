"""Prepare real, isolated catalogue records for Tag Detail browser validation."""

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select

from app.assets.model import Asset
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal
from app.core.security import read_session_claims
from app.data_products.model import DataProduct
from app.data_products.schemas import DataProductCreate
from app.glossaries.model import Glossary
from app.tags.models import Tag, TagAssignment
from app.use_cases.model import UseCase
from app.users.model import User
from scripts.prepare_tags_ui import prepare
from scripts.ui_product_fixtures import create_ui_product


def prepare_detail() -> None:
    # The reused helper refuses production and any database not explicitly ending in _test.
    output = Path("/tmp/marketplace-tag-detail-ui.json")
    prepare(output)
    payload = json.loads(output.read_text())
    with SessionLocal() as db:
        # Dedicated definitions make repeatable browser counts independent of other test catalogues.
        tag = db.scalar(select(Tag).where(Tag.slug == "tag-detail-privacy-fixture"))
        if tag is None:
            tag = Tag(
                name="Privacy compliance",
                slug="tag-detail-privacy-fixture",
                description="Content associated with data protection and privacy compliance.",
                color="#dceee3",
            )
            db.add(tag)
            db.flush()
        db.execute(delete(TagAssignment).where(TagAssignment.tag_id == tag.id))
        inactive = db.scalar(
            select(Tag).where(Tag.slug == "tag-detail-inactive-fixture")
        )
        if inactive is None:
            inactive = Tag(
                name="Legacy privacy classification",
                slug="tag-detail-inactive-fixture",
                description="Historical classifications remain available for discovery.",
                is_active=False,
            )
            db.add(inactive)
            db.flush()
        db.execute(delete(TagAssignment).where(TagAssignment.tag_id == inactive.id))
        empty = db.scalar(select(Tag).where(Tag.slug == "tag-detail-empty-fixture"))
        if empty is None:
            empty = Tag(
                name="Pending classification",
                slug="tag-detail-empty-fixture",
                description="A global tag awaiting its first assignment.",
            )
            db.add(empty)
            db.flush()
        targets = payload["targets"]
        product = db.get(DataProduct, targets["data_product"])
        case = db.get(UseCase, targets["use_case"])
        glossary = db.get(Glossary, targets["glossary"])
        term = db.get(BusinessTerm, targets["business_term"])
        asset = db.get(Asset, targets["data_asset"])
        assert product and case and glossary and term and asset
        owner = db.get_one(User, product.data_product_owner_id)
        claims = read_session_claims(payload["sessions"]["admin"])
        if claims is None:
            raise RuntimeError(
                "The generated UI fixture administrator session is invalid"
            )
        admin = db.get_one(User, claims.user_id)
        tag.is_active = True
        # Match the reference's dense groups while keeping every page a real SQL-bounded result.
        names = {
            "data_asset": (
                "customer_addresses",
                "customer_consent",
                "customer_preferences",
            ),
            "data_product": (
                "Customer Profile Data Product",
                "Customer Interaction Data Product",
                "Consent Analytics",
            ),
            "business_term": ("Personal Data", "Consent", "Data Subject"),
            "use_case": (
                "GDPR Consent Management",
                "Data Subject Access Request",
                "Privacy Risk Assessment",
            ),
            "glossary": (
                "GDPR Glossary",
                "Privacy & Data Protection",
                "Customer Vocabulary",
            ),
        }
        for kind, total in dict(
            data_asset=42, data_product=12, business_term=15, use_case=9, glossary=5
        ).items():
            db.add(
                TagAssignment(tag_id=tag.id, entity_type=kind, entity_id=targets[kind])
            )
            for index in range(total - 1):
                name = names[kind][index % 3] + (
                    f" {index // 3 + 1}" if index >= 3 else ""
                )
                if kind == "data_asset":
                    entity = Asset(
                        name=name,
                        display_name=name,
                        description="Customer information supporting responsible data protection and privacy compliance.",
                        asset_type_id=asset.asset_type_id,
                        source_system_id=asset.source_system_id,
                        origin="manual",
                        external_qualified_name=f"customer_analytics/privacy/{name}",
                    )
                elif kind == "data_product":
                    entity = create_ui_product(
                        DataProductCreate(
                            name=name,
                            definition="A governed and reusable representation of customer information for compliant analytics.",
                            domain_id=product.domain_id,
                            data_product_owner_id=product.data_product_owner_id,
                            type=product.type,
                            update_frequency="daily",
                            status="published",
                            certification_status=False,
                        ),
                        db,
                        owner,
                        admin,
                    )
                elif kind == "business_term":
                    entity = BusinessTerm(
                        name=name,
                        definition="A shared business concept for interpreting and protecting personal information.",
                        glossary_id=glossary.id,
                        business_term_owner_id=term.business_term_owner_id,
                        status="published",
                    )
                elif kind == "use_case":
                    entity = UseCase(
                        name=name,
                        description="Manage and protect customer information throughout its lifecycle.",
                        business_objective="Responsible customer data use",
                        domain_id=case.domain_id,
                        use_case_owner_id=case.use_case_owner_id,
                        type=case.type,
                        status="active",
                    )
                else:
                    entity = Glossary(
                        name=name,
                        description="Key terms and definitions related to GDPR and data protection.",
                        domain_id=glossary.domain_id,
                        glossary_owner_id=glossary.glossary_owner_id,
                        status="public",
                    )
                db.add(entity)
                db.flush()
                db.add(
                    TagAssignment(tag_id=tag.id, entity_type=kind, entity_id=entity.id)
                )
        # Inaccessible, archived and dangling targets must never appear in rendered discovery counts.
        private = Glossary(
            name=f"Hidden privacy catalogue {uuid4().hex}",
            description="PRIVATE MUST NOT LEAK",
            domain_id=glossary.domain_id,
            glossary_owner_id=glossary.glossary_owner_id,
            status="private",
        )
        db.add(private)
        db.flush()
        db.add(
            TagAssignment(tag_id=tag.id, entity_type="glossary", entity_id=private.id)
        )
        db.add(
            TagAssignment(
                tag_id=inactive.id, entity_type="data_asset", entity_id=asset.id
            )
        )
        db.commit()
        payload.update(
            tag_id=tag.id,
            inactive_tag_id=inactive.id,
            empty_tag_id=empty.id,
            hidden_name=private.name,
            source_id=asset.source_system_id,
        )
        output.write_text(json.dumps(payload))
    print(f"Tag Detail fixtures saved privately to {output}")


if __name__ == "__main__":
    # Only an explicit isolated database selection can pass the delegated seed guard.
    prepare_detail()
