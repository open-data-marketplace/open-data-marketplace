"""Publisher provenance extends retained history without changing grants or discarding superseded evidence."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.glossaries.model import Glossary
from app.users.model import User


def test_upgrade_preserves_publishers_and_grants_and_protects_history(
    migration_catalogue,
):
    # Rehearse the reviewed additive change and empty reversal only in an isolated PostgreSQL schema.
    engine, config = migration_catalogue
    command.downgrade(config, "pg_0010_agent_term_authorship")
    with Session(engine) as db, db.begin():
        human = User(username="retained-publisher", password="unused", email="")
        db.add(human)
        db.flush()
        set_audit_actor(db, human)
        domain = Domain(name="Vocabulary", description="", functional_owner_id=human.id)
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Vocabulary",
            description="",
            domain_id=domain.id,
            glossary_owner_id=human.id,
        )
        agent = ExternalAgent(
            name="Agent",
            description="",
            domain_id=domain.id,
            domain_role="reader",
            permissions=["glossary_get_context"],
            enabled=True,
        )
        application = ExternalApplication(
            name="App",
            description="",
            domain_id=domain.id,
            domain_role="reader",
            permissions=["glossary_read"],
            enabled=True,
        )
        db.add_all([glossary, agent, application])
        db.flush()
        # Legacy SQL represents the schema before the new publisher column, outside ORM auditing adapters.
        term_id = db.connection().scalar(
            text(
                "INSERT INTO business_term(glossary_id,name,definition,business_term_owner_id) VALUES (:glossary,'Retained','Meaning',:human) RETURNING id"
            ),
            {"glossary": glossary.id, "human": human.id},
        )
        db.connection().execute(
            text(
                "INSERT INTO business_term_revision(business_term_id,revision_number,name,definition,kind,state,created_by_id,published_by_id,creator_application_id,publisher_application_id,published_at) VALUES (:term,1,'Retained','Meaning','business_term','superseded',:human,:human,NULL,NULL,now()), (:term,2,'Retained','Meaning','business_term','published',NULL,NULL,:application,:application,now())"
            ),
            {"term": term_id, "human": human.id, "application": application.id},
        )
        human_id, agent_id, application_id = human.id, agent.id, application.id
    command.upgrade(config, "head")
    with engine.begin() as db:
        rows = db.execute(
            text(
                "SELECT published_by_id,publisher_application_id,publisher_agent_id FROM business_term_revision ORDER BY revision_number"
            )
        ).all()
        assert rows == [(human_id, None, None), (None, application_id, None)]
        column = next(
            row
            for row in inspect(db).get_columns("business_term_revision")
            if row["name"] == "publisher_agent_id"
        )
        assert column["nullable"]
        # Superseded agent publication remains durable history even after another publisher takes over.
        revision_id = db.scalar(
            text(
                "INSERT INTO business_term_revision(business_term_id,revision_number,name,definition,kind,state,created_by_id,publisher_agent_id,published_at) VALUES (:term,3,'Agent','Meaning','business_term','superseded',:human,:agent,now()) RETURNING id"
            ),
            {"term": term_id, "human": human_id, "agent": agent_id},
        )
        with (
            pytest.raises(DBAPIError, match="fk_term_revision_publisher_agent"),
            db.begin_nested(),
        ):
            db.execute(
                text(
                    "UPDATE business_term_revision SET publisher_agent_id=999999 WHERE id=:id"
                ),
                {"id": revision_id},
            )
    with Session(engine) as db:
        assert db.get_one(ExternalAgent, agent_id).permissions == [
            "glossary_get_context"
        ]
    with pytest.raises(RuntimeError, match="Cannot downgrade while agent-published"):
        command.downgrade(config, "pg_0010_agent_term_authorship")
    with engine.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT publisher_agent_id FROM business_term_revision WHERE id=:id"
                ),
                {"id": revision_id},
            )
            == agent_id
        )


def test_offline_downgrade_requires_retained_history_validation(monkeypatch):
    # Blind SQL rollback cannot verify that publication provenance is safe to remove.
    migration = import_module("migrations.versions.0011_agent_term_publication")
    monkeypatch.setattr(
        migration.op, "get_context", lambda: SimpleNamespace(as_sql=True)
    )
    with pytest.raises(
        RuntimeError, match="requires online retained-history validation"
    ):
        migration.downgrade()
