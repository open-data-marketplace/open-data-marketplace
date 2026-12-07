"""Create clearly synthetic Audit Explorer evidence only in an isolated PostgreSQL test catalogue."""

import json
import os
from pathlib import Path
from uuid import uuid4

from app.audit.changes import FieldChange
from app.audit.context import AuditContext
from app.audit.events import AuditEvent, AuditSubject
from app.audit.explorer import search_records
from app.audit.explorer_schemas import AuditSearch
from app.audit.service import bind_audit_context
from app.audit.vocabulary import AuditOperation, AuditSubjectType
from app.audit.writer import write_audit_event
from app.business_terms.models.term import BusinessTerm
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal, engine
from app.core.security import create_session_token, hash_password
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase
from app.users.model import User


def prepare() -> None:
    # Synthetic browser records may never populate a development application or production database.
    if (
        application_environment() != "DEVELOPMENT"
        or not (engine.url.database or "").endswith("_test")
        or engine.url.host != "127.0.0.1"
    ):
        raise SystemExit("Select a local isolated PostgreSQL database ending in _test")
    require_current_revision()
    with SessionLocal() as db:
        # One trusted fixture operation creates fictional principals and ordinary catalogue labels.
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        suffix = uuid4().hex[:10]
        admin = User(
            username="audit.admin." + suffix,
            email=suffix + "@example.test",
            password=hash_password(uuid4().hex),
            role="admin",
            firstname="Alex",
            lastname="Example",
        )
        guest = User(
            username="audit.guest." + suffix,
            email="guest" + suffix + "@example.test",
            password="not-used",
            role="guest",
        )
        db.add_all([admin, guest])
        db.flush()
        domain = Domain(
            name="Audit fixture domain",
            description="Synthetic browser validation only",
            functional_owner_id=admin.id,
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Audit fixture glossary",
            description="Synthetic",
            domain_id=domain.id,
            glossary_owner_id=admin.id,
        )
        db.add(glossary)
        db.flush()
        term = BusinessTerm(
            name="Net Revenue",
            definition="Synthetic fixture",
            glossary_id=glossary.id,
            business_term_owner_id=admin.id,
        )
        use_case = UseCase(
            name="Customer Retention",
            description="Synthetic fixture",
            business_objective="Browser validation",
            type="defensive",
            use_case_owner_id=admin.id,
            domain_id=domain.id,
        )
        agent = ExternalAgent(
            name="Governance Agent",
            description="Synthetic",
            domain_id=domain.id,
            created_by_id=admin.id,
        )
        application = ExternalApplication(
            name="Pipeline Publisher",
            description="Synthetic",
            domain_id=domain.id,
            created_by_id=admin.id,
        )
        db.add_all([term, use_case, agent, application])
        db.flush()
        events: list[
            tuple[
                AuditSubjectType,
                str,
                str,
                AuditOperation,
                AuditContext,
                str,
                dict[str, FieldChange],
            ]
        ] = [
            (
                "business_term",
                str(term.id),
                "Updated definition",
                "update",
                AuditContext.for_principal(admin),
                "business_term",
                {"status": FieldChange("draft", "published")},
            ),
            (
                "data_use_contract",
                "8002",
                "Approved addendum",
                "approve",
                AuditContext(
                    "agent", str(agent.id), "mcp", agent_id=agent.id, credential_id="12"
                ),
                "data_use_contract",
                {
                    "status": FieldChange("proposed", "approved"),
                    "current_revision_id": FieldChange(3, 4),
                },
            ),
            (
                "data_product",
                "8003",
                "Published v1.1.0",
                "publish",
                AuditContext(
                    "application",
                    str(application.id),
                    "api",
                    application_id=application.id,
                    credential_id="13",
                ),
                "data_product",
                {"current_published_version": FieldChange("1.0.0", "1.1.0")},
            ),
            (
                "use_case",
                str(use_case.id),
                "Strategic value changed",
                "update",
                AuditContext.for_principal(admin),
                "use_case",
                {"strategic_importance": FieldChange("medium", "high")},
            ),
        ]
        ids = []
        for number in range(32):
            # Repeated synthetic events exercise cursor boundaries and retained field differences.
            kind, identity, description, operation, actor, physical, fields = events[
                number % 4
            ]
            subjects = [AuditSubject(kind, identity, "primary")]
            if kind == "data_use_contract":
                subjects.append(AuditSubject("data_product", "8003", "related"))
            event = AuditEvent(
                category="business",
                operation=operation,
                subjects=tuple(subjects),
                description=description,
                object_type=physical,
                object_id=identity,
                change_model=physical,
                field_changes=fields,
                data_domain_id=domain.id,
            )
            row = write_audit_event(db, event, actor=actor)
            ids.append(row.id)
        db.commit()
        # Session tokens remain outside repository artifacts and are readable only by this local user.
        target = Path(
            os.environ.get("AUDIT_UI_FIXTURE", "/tmp/audit-explorer-browser.json")
        )
        total = search_records(
            db, admin, AuditSearch(data_domain_id=domain.id, outcome="success")
        ).statistics.event_count
        terms = search_records(
            db,
            admin,
            AuditSearch(data_domain_id=domain.id, outcome="success", q="Net Revenue"),
        ).statistics.event_count
        target.write_text(
            json.dumps(
                {
                    "session": create_session_token(admin.id),
                    "guest_session": create_session_token(guest.id),
                    "domain_id": domain.id,
                    "event_ids": ids,
                    "event_count": total,
                    "term_count": terms,
                    "username": admin.username,
                }
            )
        )
        target.chmod(0o600)
        print("Prepared synthetic Audit Explorer scenario in isolated test catalogue")


if __name__ == "__main__":
    prepare()
