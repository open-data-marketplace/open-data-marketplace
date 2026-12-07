"""Seed clearly synthetic Audit Explorer examples after the complete demo catalogue."""

import argparse
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.changes import FieldChange
from app.audit.context import AuditContext, bind_audit_context
from app.audit.events import AuditEvent, AuditSubject
from app.audit.model import AuditRecord
from app.audit.writer import write_audit_event
from app.business_terms.models.term import BusinessTerm
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent, ExternalApplication, ExternalClient
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from scripts.seed_reference_data import DOMAINS

SEED_PREFIX = "demo-audit-explorer-v1"
CLIENT_DESCRIPTION = "Synthetic Audit Explorer demo identity; no credentials or access."
CLIENT_NAME_PREFIX = "Demo Audit Explorer"
EVENT_COUNT = 32


@dataclass(frozen=True)
class SeedResult:
    created: int
    preserved: int


def demo_client(db: Session, template: ExternalClient) -> ExternalClient:
    """Reuse only this seed's disabled fictional clients, never an operator's identity."""
    client = db.scalars(
        select(ExternalClient).where(ExternalClient.name == template.name)
    ).one_or_none()
    if client is None:
        db.add(template)
        db.flush()
        return template
    if (
        client.client_type != template.client_type
        or client.description != CLIENT_DESCRIPTION
        or client.domain_id != template.domain_id
        or client.enabled
        or client.deleted_at is not None
        or client.domain_role != "reader"
        or client.permissions
    ):
        raise RuntimeError(
            f"Conflicting Audit Explorer demo identity {template.name!r}."
        )
    return client


def seed(db: Session) -> SeedResult:
    """Append a repeatable example set without changing catalogue state or audit history."""
    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        # Serialize retries on the seeded domain; operation IDs preserve existing receipts.
        domain = db.scalars(
            select(Domain)
            .where(Domain.name == DOMAINS[0].name)
            .with_for_update(of=Domain)
        ).one_or_none()
        if domain is None:
            raise RuntimeError(
                "Run scripts.seed_demo first: missing Customer Data Domain."
            )
        user = db.get(User, domain.functional_owner_id)
        term = db.scalars(
            select(BusinessTerm)
            .join(Glossary, BusinessTerm.glossary_id == Glossary.id)
            .where(Glossary.domain_id == domain.id)
            .order_by(BusinessTerm.id)
            .limit(1)
        ).first()
        # Follow the contract's selected Activity to its parent Use Case for the audit example.
        usage = db.execute(
            select(DataUseContract, UseCase, DataProduct)
            .select_from(DataUseContract)
            .join(DataUseContract.use_case_activity)
            .join(UseCaseActivity.use_case)
            .join(
                DataUseContractDataProduct,
                DataUseContractDataProduct.data_use_contract_id == DataUseContract.id,
            )
            .join(
                DataProduct,
                DataUseContractDataProduct.data_product_id == DataProduct.id,
            )
            .where(UseCase.domain_id == domain.id, DataProduct.domain_id == domain.id)
            .order_by(DataUseContract.id, DataProduct.id)
            .limit(1)
        ).first()
        if user is None or term is None or usage is None:
            raise RuntimeError(
                "Run scripts.seed_demo first: missing demo owner, Business Term or Contract/Product usage."
            )
        contract, use_case, product = usage
        agent = demo_client(
            db,
            ExternalAgent(
                name=f"{CLIENT_NAME_PREFIX} Governance Agent",
                description=CLIENT_DESCRIPTION,
                domain_id=domain.id,
                created_by_id=user.id,
            ),
        )
        application = demo_client(
            db,
            ExternalApplication(
                name=f"{CLIENT_NAME_PREFIX} Pipeline Publisher",
                description=CLIENT_DESCRIPTION,
                domain_id=domain.id,
                created_by_id=user.id,
            ),
        )
        # Actual IDs make subject links navigable; every example is explicitly marked synthetic.
        scenarios = (
            (
                AuditEvent(
                    category="business",
                    operation="update",
                    subjects=(AuditSubject("business_term", str(term.id), "primary"),),
                    description="Synthetic demo audit: Business Term status changed",
                    change_model="business_term",
                    field_changes={"status": FieldChange("draft", "published")},
                    data_domain_id=domain.id,
                ),
                AuditContext.for_principal(user),
            ),
            (
                AuditEvent(
                    category="business",
                    operation="approve",
                    subjects=(
                        AuditSubject("data_use_contract", str(contract.id), "primary"),
                        AuditSubject("data_product", str(product.id), "related"),
                        AuditSubject("use_case", str(use_case.id), "related"),
                    ),
                    description="Synthetic demo audit: Data Use Contract approved",
                    change_model="data_use_contract",
                    field_changes={"status": FieldChange("proposed", "approved")},
                    data_domain_id=domain.id,
                ),
                AuditContext("agent", str(agent.id), "mcp", agent_id=agent.id),
            ),
            (
                AuditEvent(
                    category="business",
                    operation="publish",
                    subjects=(
                        AuditSubject("data_product", str(product.id), "primary"),
                    ),
                    description="Synthetic demo audit: Data Product version published",
                    change_model="data_product",
                    field_changes={
                        "current_published_version": FieldChange("1.0.0", "1.1.0")
                    },
                    data_domain_id=domain.id,
                ),
                AuditContext(
                    "application",
                    str(application.id),
                    "api",
                    application_id=application.id,
                ),
            ),
            (
                AuditEvent(
                    category="business",
                    operation="update",
                    subjects=(AuditSubject("use_case", str(use_case.id), "primary"),),
                    description="Synthetic demo audit: Use Case strategic value changed",
                    change_model="use_case",
                    field_changes={
                        "strategic_importance": FieldChange("medium", "high")
                    },
                    data_domain_id=domain.id,
                ),
                AuditContext.for_principal(user),
            ),
        )
        operation_ids = [f"{SEED_PREFIX}:{number:02d}" for number in range(EVENT_COUNT)]
        existing = set(
            db.scalars(
                select(AuditRecord.operation_id).where(
                    AuditRecord.operation_id.in_(operation_ids)
                )
            )
        )
        for number, operation_id in enumerate(operation_ids):
            if operation_id in existing:
                continue
            event, actor = scenarios[number % len(scenarios)]
            write_audit_event(
                db,
                replace(
                    event,
                    operation_id=operation_id,
                    correlation_id=SEED_PREFIX,
                    metadata={"synthetic": True, "seed": SEED_PREFIX},
                ),
                actor=actor,
            )
    return SeedResult(created=EVENT_COUNT - len(existing), preserved=len(existing))


def main() -> None:
    """Require a migrated, explicitly acknowledged non-production demo database."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument(
        "--confirm", action="store_true", help="write synthetic audit examples"
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Audit Explorer demo seeds cannot run in production.")
    database = engine.url.database
    if not database or not database.strip() or args.database_name != database:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database!r}. Re-run with --confirm.")
    require_current_revision()
    with SessionLocal() as db:
        result = seed(db)
    print(
        f"Audit Explorer synthetic demo events: {result.created} created, "
        f"{result.preserved} preserved."
    )


if __name__ == "__main__":
    main()
