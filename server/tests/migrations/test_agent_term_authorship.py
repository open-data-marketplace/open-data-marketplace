"""Agent attribution extends retained Term history without changing grants or inventing human authors."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.principal import AgentPrincipal
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.schemas import BusinessTermCreate
from app.business_terms.service import stage_draft_term
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.glossaries.model import Glossary
from app.users.model import User


def test_upgrade_retains_authors_and_grants_and_guards_downgrade(migration_catalogue):
    # Rehearse the additive upgrade only inside the fixture-owned PostgreSQL schema.
    engine, config = migration_catalogue
    command.downgrade(config, "pg_0009_merge_application_access")
    with Session(engine) as db, db.begin():
        human = User(username="retained-author", password="unused", email="")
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
        ids = human.id, domain.id, glossary.id, agent.id, application.id
        term_id = db.connection().scalar(
            text(
                "INSERT INTO business_term(glossary_id,name,definition,business_term_owner_id) VALUES (:glossary,'Retained','Meaning',:owner) RETURNING id"
            ),
            {"glossary": glossary.id, "owner": human.id},
        )
        # Old schema writers know only human/application authors; migration must preserve both.
        db.connection().execute(
            text(
                "INSERT INTO business_term_revision(business_term_id,revision_number,name,definition,kind,state,created_by_id,creator_application_id) VALUES (:term,1,'Retained','Meaning','business_term','draft',:human,NULL), (:term,2,'Retained','Meaning','business_term','draft',NULL,:application)"
            ),
            {"term": term_id, "human": human.id, "application": application.id},
        )
    command.upgrade(config, "head")
    with engine.connect() as db:
        rows = db.execute(
            text(
                "SELECT created_by_id,creator_application_id,creator_agent_id FROM business_term_revision ORDER BY revision_number"
            )
        ).all()
        assert rows == [(ids[0], None, None), (None, ids[4], None)]
        column = next(
            row
            for row in inspect(db).get_columns("business_term_revision")
            if row["name"] == "creator_agent_id"
        )
        assert column["nullable"]
    with Session(engine) as db, db.begin():
        assert db.get_one(ExternalAgent, ids[3]).permissions == ["glossary_get_context"]
        principal = AgentPrincipal(ids[3], 1, "Agent", ids[1], "reader", frozenset())
        set_audit_actor(db, principal)
        term = stage_draft_term(
            db,
            BusinessTermCreate(
                glossary_id=ids[2],
                name="Agent draft",
                definition="Meaning",
                business_term_owner_id=ids[0],
            ),
            principal,
        )
        revision_id, agent_term_id = term.working_revision_id, term.id
    with Session(engine) as db:
        revision = db.get_one(BusinessTermRevision, revision_id)
        assert (
            revision.creator_agent_id == ids[3]
            and revision.created_by_id is None
            and revision.creator_application_id is None
        )
        # Authorship is immutable content, not a lifecycle field a later editor can reassign.
        revision.creator_agent_id = ids[4]
        with pytest.raises(ValueError, match="Revision content is immutable"):
            db.flush()
        db.rollback()
    # Every revision still has exactly one author, even for direct SQL writers.
    with engine.begin() as db:
        with (
            pytest.raises(DBAPIError, match="ck_term_revision_creator_actor"),
            db.begin_nested(),
        ):
            db.execute(
                text(
                    "INSERT INTO business_term_revision(business_term_id,revision_number,name,definition,kind,state,created_by_id,creator_agent_id) VALUES (:term,100,'Bad','Meaning','business_term','draft',:human,:agent)"
                ),
                {"term": agent_term_id, "human": ids[0], "agent": ids[3]},
            )
    with pytest.raises(RuntimeError, match="Cannot downgrade while agent-authored"):
        command.downgrade(config, "pg_0009_merge_application_access")
    # Rejected reversal retains durable authorship instead of dropping or reassigning it.
    with Session(engine) as db:
        assert db.get_one(BusinessTermRevision, revision_id).creator_agent_id == ids[3]


def test_offline_downgrade_cannot_skip_retained_history_validation(monkeypatch):
    # Generating blind rollback SQL cannot establish that no durable agent history exists.
    migration = import_module("migrations.versions.0010_agent_term_authorship")
    monkeypatch.setattr(
        migration.op, "get_context", lambda: SimpleNamespace(as_sql=True)
    )
    with pytest.raises(
        RuntimeError, match="requires online retained-history validation"
    ):
        migration.downgrade()
