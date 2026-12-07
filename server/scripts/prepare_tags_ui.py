"""Prepare isolated, real-API catalogue fixtures for the Tags Playwright walkthrough."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

# Register every relationship target before service imports construct eager loaders.
from app.core.database import model_registry  # noqa: F401

# isort: split
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset, AssetType
from app.business_terms.schemas import BusinessTermCreate
from app.business_terms.service import create_term
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.core.security import create_session_token, hash_password
from app.data_products.schemas import DataProductCreate
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.tags.models import Tag, TagAssignment
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.ui_product_fixtures import create_ui_product


def prepare(output: Path) -> None:
    # Visual validation must never seed or migrate the development application or production database.
    if application_environment() == "PRODUCTION" or not (
        engine.url.database or ""
    ).endswith("_test"):
        raise RuntimeError(
            "Tags visual fixtures require an isolated database ending in _test"
        )
    prefix = f"tags-ui-{uuid4().hex[:10]}"
    password = hash_password(uuid4().hex)
    with SessionLocal() as db:
        # Human sessions exercise the real HTTP authentication and resource policies in the browser.
        users = {
            role: User(
                username=f"{prefix}-{role}",
                firstname=first,
                lastname="Example",
                email=f"{prefix}-{role}@example.test",
                role="admin" if role == "admin" else "guest",
                password=password,
            )
            for role, first in (
                ("admin", "Alex"),
                ("custodian", "Tess"),
                ("steward", "Robin"),
                ("owner", "Morgan"),
                ("lead", "Iris"),
                ("reader", "Sam"),
            )
        }
        db.add_all(users.values())
        db.flush()
        domain = Domain(
            name="Customer Analytics",
            description="Trusted customer information and responsible data reuse.",
            functional_owner_id=users["owner"].id,
            icon="users",
        )
        db.add(domain)
        db.flush()
        for role, responsibility in (
            ("owner", "data_domain_owner"),
            ("steward", "steward"),
            ("lead", "lead_data_steward"),
        ):
            db.add(
                UserDomainResponsibility(
                    user_id=users[role].id, domain_id=domain.id, role=responsibility
                )
            )
        applications = []
        for name in ("Banking", "Payments", "SEPA"):
            application = ApplicationDomain(
                name=name,
                description=f"{name} application systems",
                application_domain_owner_id=users["admin"].id,
                parent_application_domain_id=applications[-1].id
                if applications
                else None,
            )
            db.add(application)
            db.flush()
            applications.append(application)
        db.add(
            UserApplicationDomainResponsibility(
                user_id=users["custodian"].id,
                application_domain_id=applications[0].id,
                role="data_custodian",
            )
        )
        source = SourceSystem(
            code=prefix,
            # Repeated walkthroughs retain earlier isolated fixtures without colliding on the unique source name.
            name=f"Customer Analytics Unity Catalog ({prefix})",
            source_type="unity_catalog",
            application_domain_id=applications[-1].id,
            data_domain_id=domain.id,
            description="Governed customer metadata for analytics.",
        )
        db.add(source)
        asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        if asset_type is None:
            asset_type = AssetType(code="table", name="Table", is_active=True)
            db.add(asset_type)
        db.flush()
        asset = Asset(
            asset_type_id=asset_type.id,
            name="customers",
            display_name="Customers",
            description="Raw customer records originating from the CRM source. Governed identifiers and contact information support customer analytics.",
            source_system_id=source.id,
            origin="manual",
            status="active",
            external_qualified_name=f"{prefix}.bronze_crm.customers",
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
            data_owner_id=users["owner"].id,
            data_owner_since=datetime.now(UTC).replace(tzinfo=None),
        )
        db.add(asset)
        db.flush()
        product = create_ui_product(
            DataProductCreate(
                name="Customer 360",
                definition="Customer 360 provides a consolidated and trusted view of our customers across products, channels and touchpoints. It supports analytics, reporting and operational use cases, with clear ownership and shared governance.",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=users["owner"].id,
                domain_id=domain.id,
                certification_status=True,
                status="published",
                exposed_asset_ids=[asset.id],
            ),
            db,
            users["owner"],
            users["admin"],
        )
        case = UseCase(
            name="Customer Retention Analysis",
            description="Understand customer needs and identify opportunities to improve retention using trusted data.",
            business_objective="Identify churn patterns and prioritise helpful, responsible customer outreach.",
            type="offensive",
            status="active",
            domain_id=domain.id,
            use_case_owner_id=users["owner"].id,
        )
        glossary = Glossary(
            name="Customer Glossary",
            description="Shared definitions for customer analytics, privacy and responsible data use.",
            domain_id=domain.id,
            glossary_owner_id=users["owner"].id,
            status="public",
        )
        db.add_all([asset, product, case, glossary])
        db.flush()
        term = create_term(
            db,
            BusinessTermCreate(
                name="Customer",
                definition="A person or organisation that holds an insurance policy or receives a service from the insurer.",
                glossary_id=glossary.id,
                business_term_owner_id=users["owner"].id,
                status="published",
            ),
            users["admin"],
            commit=False,
        )
        # Definitions are global; reuse any matching existing Tag instead of making per-domain copies.
        tags = []
        for name, slug, color, description in (
            ("GDPR", "gdpr", "#dce1ff", "Personal data regulations"),
            ("Customer data", "customer-data", "#dceee3", "Customer-related metadata"),
            ("AI Ready", "ai-ready", "#e9dcfa", "Prepared for responsible AI use"),
            (
                "Critical data",
                "critical-data",
                "#fadbd9",
                "Business-critical information",
            ),
            ("Finance", "finance", "#fff0c2", "Financial data and reporting"),
            (
                "Confidential",
                "confidential",
                "#f3e2ce",
                "Restricted business information",
            ),
            ("Quality assured", "quality-assured", "#cdeef4", "Validated data quality"),
            (
                "Reference data",
                "reference-data",
                "#ece8e2",
                "Shared reference information",
            ),
            ("Regulatory", "regulatory", "#dceee3", "Regulatory reporting metadata"),
        ):
            tag = db.scalar(select(Tag).where(Tag.name == name))
            if tag is None:
                tag = Tag(
                    name=name,
                    slug=slug,
                    color=color,
                    description=description,
                    is_active=True,
                )
                db.add(tag)
                db.flush()
            tags.append(tag)
        targets = {
            "data_product": product.id,
            "use_case": case.id,
            "glossary": glossary.id,
            "business_term": term.id,
            "data_asset": asset.id,
        }
        for kind, identity in targets.items():
            for tag in tags[:3]:
                if tag.is_active:
                    db.add(
                        TagAssignment(
                            tag_id=tag.id,
                            entity_type=kind,
                            entity_id=identity,
                            assigned_by=users["admin"].id,
                        )
                    )
        db.commit()
        # Session tokens are temporary test credentials, written privately and never included in repository artifacts.
        payload = {
            "targets": targets,
            "domain_id": domain.id,
            "application_domain_id": applications[-1].id,
            "tags": {tag.name: tag.id for tag in tags},
            "sessions": {
                role: create_session_token(
                    user.id, session_version=user.session_version
                )
                for role, user in users.items()
            },
        }
        output.touch(mode=0o600, exist_ok=True)
        output.chmod(0o600)
        output.write_text(json.dumps(payload))
    print(f"Tags UI fixture metadata saved to {output}; database is isolated")


if __name__ == "__main__":
    # Require an explicit opt-in database through DB_NAME; the default app database fails the guard above.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("/tmp/marketplace-tags-ui.json")
    )
    prepare(parser.parse_args().output)
