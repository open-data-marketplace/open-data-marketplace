"""Disposable catalogue for the opt-in browser/FastAPI/MySQL reporting test."""

import json
import sys
from uuid import uuid4

from sqlalchemy import bindparam, delete, select, text
from sqlalchemy.orm import Session

from app.activity.model import MarketplaceActivity
from app.audit.context import AuditContext, bind_audit_context
from app.audit.model import AuditRecord
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine
from app.core.security import hash_password
from app.data_issues.model import DataIssue, DataIssueEvent, DataIssueSubject
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User


def seed() -> dict:
    # A unique local account exercises real session attribution without existing catalogue data.
    token = uuid4().hex
    password = f"Browser-{token}-A1!"
    with Session(engine) as db:
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        reporter = User(
            username=f"issue-browser-{token}",
            password=hash_password(password),
            email=f"{token}@example.test",
            firstname="Browser",
            lastname="Reporter",
        )
        owner = User(
            username=f"issue-owner-{token}",
            password=hash_password(uuid4().hex),
            email=f"owner-{token}@example.test",
            display_name="Reporting Product Owner",
        )
        db.add_all([reporter, owner])
        db.flush()
        domain = Domain(
            name=f"Reporting Domain {token}",
            description="Disposable browser verification",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.flush()
        db.add(
            UserDomainResponsibility(
                user_id=owner.id, domain_id=domain.id, role="steward"
            )
        )
        product = DataProduct(
            name=f"Reporting Product {token}",
            definition="Disposable reporting verification",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=owner.id,
            domain_id=domain.id,
            certification_status=False,
            status="ideation",
        )
        db.add(product)
        db.commit()
        return {
            "username": reporter.username,
            "password": password,
            "reporter_id": reporter.id,
            "owner_id": owner.id,
            "product_id": product.id,
            "product_name": product.name,
            "domain_id": domain.id,
            "domain_name": domain.name,
        }


def verify(data: dict) -> None:
    # Read authoritative persistence after browser submission, independently of API response rendering.
    with Session(engine) as db:
        issues = list(
            db.scalars(
                select(DataIssue).where(DataIssue.reporter_id == data["reporter_id"])
            )
        )
        assert len(issues) == 2
        assert {row.suggested_assignee_id for row in issues} == {None, data["owner_id"]}
        for issue in issues:
            assert issue.owner_id is None and issue.category is None
            assert (
                issue.title == "Browser integration concern"
                and issue.description == "Verified through the real API"
            )
            assert (
                issue.data_domain_id == data["domain_id"] and issue.origin == "MANUAL"
            )
            subjects = list(
                db.scalars(
                    select(DataIssueSubject).where(
                        DataIssueSubject.issue_id == issue.id
                    )
                )
            )
            assert (
                len(subjects) == 1
                and subjects[0].role == "PRIMARY"
                and subjects[0].data_product_id == data["product_id"]
            )
            assert db.scalar(
                select(DataIssueEvent.id).where(
                    DataIssueEvent.issue_id == issue.id,
                    DataIssueEvent.actor_id == data["reporter_id"],
                )
            )
            assert db.scalar(
                select(AuditRecord.id).where(
                    AuditRecord.object_type == "data_issue",
                    AuditRecord.object_id == str(issue.id),
                    AuditRecord.user_id == data["reporter_id"],
                )
            )


def cleanup(data: dict) -> None:
    # Test-only Core deletes remove only this fixture's records, including normally immutable receipts.
    with engine.begin() as connection:
        ids = list(
            connection.scalars(
                select(DataIssue.id).where(DataIssue.reporter_id == data["reporter_id"])
            )
        )
        connection.execute(
            delete(DataIssueSubject).where(DataIssueSubject.issue_id.in_(ids))
        )
        if ids:
            for query in (
                "UPDATE data_issue SET current_revision_id = NULL WHERE id IN :ids",
                "UPDATE data_issue_revision SET parent_revision_id = NULL WHERE issue_id IN :ids",
                "DELETE FROM data_issue_revision WHERE issue_id IN :ids",
            ):
                connection.execute(
                    text(query).bindparams(bindparam("ids", expanding=True)),
                    {"ids": ids},
                )
        connection.execute(
            delete(DataIssueEvent).where(DataIssueEvent.issue_id.in_(ids))
        )
        connection.execute(delete(DataIssue).where(DataIssue.id.in_(ids)))
        connection.execute(
            delete(AuditRecord).where(AuditRecord.user_id == data["reporter_id"])
        )
        connection.execute(
            delete(MarketplaceActivity).where(
                MarketplaceActivity.user_id.in_([data["reporter_id"], data["owner_id"]])
            )
        )
        connection.execute(
            delete(DataProduct).where(DataProduct.id == data["product_id"])
        )
        connection.execute(
            delete(UserDomainResponsibility).where(
                UserDomainResponsibility.domain_id == data["domain_id"]
            )
        )
        connection.execute(delete(Domain).where(Domain.id == data["domain_id"]))
        connection.execute(
            delete(User).where(User.id.in_([data["reporter_id"], data["owner_id"]]))
        )


if __name__ == "__main__":
    # Refuse all fixture mutations outside an explicitly isolated test database.
    if not (engine.url.database or "").endswith("_test"):
        raise RuntimeError(
            "Browser fixtures require an isolated database ending in _test"
        )
    mode = sys.argv[1]
    if mode == "seed":
        print(json.dumps(seed()))
    elif mode == "verify":
        verify(json.load(sys.stdin))
    elif mode == "cleanup":
        cleanup(json.load(sys.stdin))
    else:
        raise ValueError("Choose seed, verify or cleanup")
