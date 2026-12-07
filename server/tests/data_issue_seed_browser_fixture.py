"""Provision the complete issue seed only in an empty, explicitly isolated browser database."""

import json
import secrets
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.audit.context import AuditContext, bind_audit_context
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password
from app.data_issues.indexing import register
from app.data_issues.model import DataIssue, DataIssueRevision
from app.domains.model import Domain
from app.users.model import User
from scripts import seed_data_issues as demo
from tests.scripts.test_data_issue_seed_mysql import seed_catalogue


def seed() -> dict[str, object]:
    if engine.dialect.name != "postgresql" or not (
        (engine.url.database or "").startswith("marketplace_seed_browser")
        and (engine.url.database or "").endswith("_test")
    ):
        raise RuntimeError(
            "Seed browser fixtures require marketplace_seed_browser*_test"
        )
    register()
    password = secrets.token_urlsafe(24)
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Domain)):
            raise RuntimeError(
                "Use a fresh isolated browser database; existing data is never reset"
            )
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        at = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        seed_catalogue(db, at)
        reviewer = User(
            username=f"seed-browser-{secrets.token_hex(8)}",
            password=hash_password(password),
            email="seed-reviewer@example.test",
            firstname="Seed",
            lastname="Reviewer",
            role="admin",
        )
        db.add(reviewer)
        db.flush()
        report = demo.seed(db, reference=at)
        issues = []
        for key, (marker, _) in demo.manifests(db).items():
            issue = db.get_one(DataIssue, marker.issue_id)
            issues.append(
                {
                    "key": key,
                    "id": issue.id,
                    "status": issue.status,
                    "title": issue.title,
                }
            )
        failed = db.scalar(
            select(DataIssueRevision).where(
                DataIssueRevision.change_type == "VERIFICATION_REJECTED"
            )
        )
        assert failed is not None
        result = {
            "username": reviewer.username,
            "password": password,
            "issues": issues,
            "retry_id": failed.issue_id,
            "counts": report,
        }
        db.commit()
        return result


if __name__ == "__main__":
    print(json.dumps(seed()))
