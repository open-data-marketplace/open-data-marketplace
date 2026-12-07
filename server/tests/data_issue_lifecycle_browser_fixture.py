"""Isolated catalogue setup and independent persistence checks for the real lifecycle."""

import hashlib
import json
import sys
from datetime import UTC, datetime
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.audit.model import AuditRecord
from app.core.database.session import engine
from app.core.security import hash_password
from app.data_issues.attachments import attachment_path
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueRevision,
    DataIssueSubject,
)
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.issue_reporting_browser_fixture import cleanup as cleanup_reporting
from tests.issue_reporting_browser_fixture import seed as seed_reporting


class Fixture(BaseModel):
    username: str
    password: str
    reporter_id: int
    owner_id: int
    product_id: int
    product_name: str
    domain_id: int
    domain_name: str
    owner_username: str = ""
    marker: str = ""


class Inspection(BaseModel):
    issue_id: int
    marker: str


def seed() -> Fixture:
    # Reuse the real reporting catalogue and give its existing owner verification authority.
    data = Fixture.model_validate(seed_reporting())
    with Session(engine) as db:
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        owner = db.get(User, data.owner_id)
        assert owner is not None
        owner.firstname = "Reporting"
        owner.lastname = "Product Owner"
        owner.password = hash_password(data.password)
        role = db.scalar(
            select(UserDomainResponsibility).where(
                UserDomainResponsibility.user_id == data.owner_id,
                UserDomainResponsibility.domain_id == data.domain_id,
            )
        )
        assert role is not None
        role.role = "data_domain_owner"
        data.owner_username = owner.username
        data.marker = f"[E2E Lifecycle {uuid4().hex}]"
        db.commit()
    return data


def inspect(data: Inspection) -> dict[str, object]:
    # The exact marker and key prevent accidental inspection of a different issue or database.
    with engine.connect() as connection:
        row = (
            connection.execute(
                select(DataIssue.__table__).where(
                    DataIssue.id == data.issue_id,
                    DataIssue.title.contains(data.marker),
                )
            )
            .mappings()
            .one()
        )
        result: dict[str, object] = {"issue": dict(row)}
        for name, model in (
            ("subjects", DataIssueSubject),
            ("actions", DataIssueAction),
            ("evidence", DataIssueEvidence),
            ("events", DataIssueEvent),
            ("revisions", DataIssueRevision),
        ):
            table = model.__table__
            result[name] = [
                dict(item)
                for item in connection.execute(
                    select(table)
                    .where(table.c.issue_id == data.issue_id)
                    .order_by(table.c.id)
                ).mappings()
            ]
        files = []
        for evidence in connection.execute(
            select(DataIssueEvidence.attachment_ref).where(
                DataIssueEvidence.issue_id == data.issue_id,
                DataIssueEvidence.attachment_ref.is_not(None),
            )
        ).scalars():
            assert evidence is not None
            path = attachment_path(evidence)
            files.append(
                {
                    "key": evidence,
                    "size": path.stat().st_size,
                    "mode": path.stat().st_mode & 0o777,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        result["files"] = files
        return jsonable_encoder(
            result,
            custom_encoder={
                datetime: lambda value: value.replace(tzinfo=UTC).isoformat()
            },
        )


def cleanup(data: Fixture) -> None:
    # Remove only this disposable reporter's work, including private evidence and action records.
    with engine.begin() as connection:
        ids = select(DataIssue.id).where(DataIssue.reporter_id == data.reporter_id)
        keys = list(
            connection.scalars(
                select(DataIssueEvidence.attachment_ref).where(
                    DataIssueEvidence.issue_id.in_(ids),
                    DataIssueEvidence.attachment_ref.is_not(None),
                )
            )
        )
        connection.execute(
            delete(DataIssueEvidence).where(DataIssueEvidence.issue_id.in_(ids))
        )
        connection.execute(
            delete(DataIssueAction).where(DataIssueAction.issue_id.in_(ids))
        )
        connection.execute(
            delete(AuditRecord).where(AuditRecord.user_id == data.owner_id)
        )
    cleanup_reporting(data.model_dump())
    for key in keys:
        assert key is not None
        attachment_path(key).unlink()


if __name__ == "__main__":
    # Never seed, delete or inspect records through a production or application-development database.
    if engine.url.host not in {"localhost", "127.0.0.1", "::1"} or not (
        engine.url.database or ""
    ).endswith("_test"):
        raise RuntimeError(
            "Lifecycle fixtures require a local isolated *_test database"
        )
    match sys.argv[1]:
        case "seed":
            print(seed().model_dump_json())
        case "inspect":
            print(json.dumps(inspect(Inspection.model_validate(json.load(sys.stdin)))))
        case "cleanup":
            cleanup(Fixture.model_validate(json.load(sys.stdin)))
        case _:
            raise ValueError("Choose seed, inspect or cleanup")
