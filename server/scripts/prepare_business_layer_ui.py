"""Prepare disposable real-API Business layer records for Playwright comparisons."""

import json
from pathlib import Path
from uuid import uuid4

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext
from app.audit.service import set_audit_context
from app.business_terms.schemas import BusinessTermCreate, BusinessTermKind
from app.business_terms.service import create_term
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.core.security import create_session_token, hash_password
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.schemas import CDECreate
from app.critical_data_elements.service import create as create_cde
from app.domains.model import Domain
from app.glossaries.schemas import GlossaryWrite
from app.glossaries.service import create_glossary
from app.users.model import User


def prepare(output: Path) -> None:
    # Evidence data is permitted only in a dedicated test database, never the application catalogue.
    if application_environment() == "PRODUCTION" or not (
        engine.url.database or ""
    ).endswith("_test"):
        raise RuntimeError(
            "Business layer browser fixtures require an isolated _test database"
        )
    with SessionLocal() as db:
        set_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        user = User(
            username=f"business-layer-{uuid4().hex[:10]}",
            firstname="Alex",
            lastname="Morgan",
            email=f"{uuid4().hex}@example.test",
            password=hash_password(uuid4().hex),
            role="admin",
        )
        db.add(user)
        db.commit()
        domains = {}
        for name in ("Customer", "Products", "Sales", "Insurance"):
            # Separate domains make filtering and Collection accountability visible in the browser.
            set_audit_context(
                db, AuditContext.for_system("seed-loader", source="system")
            )
            domain = Domain(
                name=name,
                description=f"{name} business concepts",
                functional_owner_id=user.id,
            )
            db.add(domain)
            db.commit()
            domains[name] = domain
        collections = {}
        for name, domain, intent in (
            ("Customer foundations", "Customer", True),
            ("Product catalogue", "Products", True),
            ("Sales operations", "Sales", True),
            ("Policy foundations", "Insurance", True),
            ("Enterprise terminology", "Customer", False),
        ):
            # Both empty Collections and general Glossaries remain available to the creation selector.
            collections[name] = create_glossary(
                GlossaryWrite(
                    name=name,
                    description=f"Shared {domain.lower()} definitions",
                    domain_id=domains[domain].id,
                    glossary_owner_id=user.id,
                    is_collection=intent,
                ),
                db,
                user,
            )
        terms = {}
        examples: tuple[tuple[str, str, BusinessTermKind, str], ...] = (
            (
                "Customer",
                "A person or organisation with a business relationship.",
                "business_object",
                "Customer foundations",
            ),
            (
                "Customer identifier",
                "The unique identifier assigned to a customer.",
                "business_attribute",
                "Customer foundations",
            ),
            (
                "Date of birth",
                "The calendar date on which a person was born.",
                "business_attribute",
                "Customer foundations",
            ),
            (
                "Product",
                "An offering made available to customers.",
                "business_object",
                "Product catalogue",
            ),
            (
                "Product category",
                "The business grouping used to classify a product.",
                "business_attribute",
                "Product catalogue",
            ),
            (
                "Sales Order",
                "A request to purchase products under agreed terms.",
                "business_object",
                "Sales operations",
            ),
            (
                "Customer retention",
                "The ability to maintain customer relationships over time.",
                "business_term",
                "Customer foundations",
            ),
        )
        for name, definition, kind, collection in examples:
            terms[name] = create_term(
                db,
                BusinessTermCreate(
                    name=name,
                    definition=definition,
                    kind=kind,
                    glossary_id=collections[collection].id,
                    business_term_owner_id=user.id,
                    status="draft" if name == "Product category" else "published",
                ),
                user,
            )
        designation = create_cde(
            db,
            user,
            CDECreate(
                business_term_id=terms["Customer identifier"].id,
                criticality=Criticality.HIGH,
                justification="Customer identity supports reliable reporting.",
            ),
        )
        # Only the private fixture contains the temporary session; screenshots contain no credentials.
        output.parent.mkdir(parents=True, exist_ok=True)
        output.touch(mode=0o600)
        output.write_text(
            json.dumps(
                {
                    "session": create_session_token(user.id),
                    "terms": {name: term.id for name, term in terms.items()},
                    "collections": {
                        name: collection.id for name, collection in collections.items()
                    },
                    "cde": designation.id,
                }
            )
        )


if __name__ == "__main__":
    # Keep credentials outside the repository in a private caller-selected evidence fixture.
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    prepare(parser.parse_args().output)
