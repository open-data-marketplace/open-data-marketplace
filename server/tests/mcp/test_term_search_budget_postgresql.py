"""Business Term search must reauthorize each page without per-Term SQL."""

from contextlib import nullcontext

import pytest
from fastapi import HTTPException
from sqlalchemy import event, null
from sqlalchemy.orm import sessionmaker

from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.mcp import service
from app.mcp.schemas import SearchBusinessTermsInput
from app.users.model import User
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture(scope="module")
def term_world():
    # Keep one page in the agent's Domain and put restricted vocabulary beside it.
    with isolated_catalogue("_term_search_budget") as (isolated, _):
        sessions = sessionmaker(isolated)
        with sessions.begin() as db:
            reader, steward = [
                User(
                    username=name,
                    email=f"{name}@example.test",
                    password="fixture",
                    role="guest",
                )
                for name in ("reader203", "steward203")
            ]
            db.add_all([reader, steward])
            db.flush()
            domain, other = [
                Domain(
                    name=name, description="Vocabulary", functional_owner_id=steward.id
                )
                for name in ("Primary", "Other")
            ]
            db.add_all([domain, other])
            db.flush()
            glossaries = [
                Glossary(
                    name=f"Terms {i:02}",
                    description="Budget",
                    domain_id=other.id if i == 51 else domain.id,
                    glossary_owner_id=steward.id,
                    status="private" if i == 50 else "public",
                    is_collection=True,
                )
                for i in range(52)
            ]
            db.add_all(glossaries)
            db.flush()
            # Distinct owners and Glossaries expose per-item loads even with ORM caching.
            ids = []
            for i, glossary in enumerate(glossaries):
                owner = User(
                    username=f"owner203-{i}",
                    email=f"owner203-{i}@example.test",
                    password="fixture",
                )
                db.add(owner)
                db.flush()
                name = f"Vocabulary {i:02}" if i < 50 else f"Boundary {i}"
                term = BusinessTerm(
                    name=name,
                    definition=f"Meaning {i}",
                    kind="business_object",
                    glossary_id=glossary.id,
                    business_term_owner_id=owner.id,
                    status="published",
                )
                db.add(term)
                db.flush()
                ids.append(term.id)
                revision = BusinessTermRevision(
                    business_term_id=term.id,
                    revision_number=1,
                    name=name,
                    definition=term.definition,
                    state="published",
                    created_by_id=steward.id,
                )
                db.add(revision)
                db.flush()
                term.published_revision_id = revision.id
                for ordinal, key in [(2, "Acronym"), (0, "Synonym"), (1, "Note")]:
                    db.add(
                        BusinessTermRevisionProperty(
                            revision_id=revision.id,
                            ordinal=ordinal,
                            name=key,
                            value=f"{key} {i}",
                        )
                    )
            reader_id, domain_id = reader.id, domain.id
        yield sessions, reader_id, domain_id, ids


def _agent(domain_id: int) -> AgentPrincipal:
    # Independent agents can only discover public vocabulary in their own Domain.
    return AgentPrincipal(
        1, 1, "Term reader", domain_id, "reader", frozenset({"business_term_search"})
    )


@pytest.mark.parametrize("machine", [False, True])
@pytest.mark.parametrize("limit", [1, 20, 50])
def test_term_page_budget(term_world, machine: bool, limit: int):
    # Count the complete search in a fresh Session, excluding principal setup.
    sessions, reader, domain, ids = term_world
    with sessions() as db:
        actor = _agent(domain) if machine else db.get_one(User, reader)
        with (
            scoped_agent_session(db, actor)
            if isinstance(actor, AgentPrincipal)
            else nullcontext()
        ):
            statements: list[str] = []

            def record(conn, cur, sql, params, context, many):
                # Search predicates may mention properties too. Count their projection separately.
                if sql.lstrip().upper().startswith(("SELECT", "WITH")):
                    statements.append(sql)

            conn = db.connection()
            event.listen(conn, "before_cursor_execute", record)
            try:
                page = service.search_business_terms(
                    SearchBusinessTermsInput(query="Vocabulary", limit=limit), db, actor
                )
            finally:
                event.remove(conn, "before_cursor_execute", record)
            assert len(statements) <= 9
            assert (
                sum(
                    "business_term_revision_property.value" in sql.split("FROM")[0]
                    for sql in statements
                )
                == 1
            )
            assert page.pagination.total == 50
            assert [item.id for item in page.items] == ids[:limit]
            for i, item in enumerate(page.items):
                assert item.name == f"Vocabulary {i:02}"
                assert item.description == f"Meaning {i}"
                assert item.synonyms == [f"Synonym {i}", f"Acronym {i}"]
                assert item.glossary_name == f"Terms {i:02}"
                assert item.domain_name == "Primary"
                assert item.owner.display_name == f"owner203-{i}"


@pytest.mark.parametrize("machine", [False, True])
def test_term_visibility_and_empty_page(term_world, machine: bool):
    # The private Glossary is hidden from both readers. Only the human sees the other Domain.
    sessions, reader, domain, ids = term_world
    with sessions() as db:
        actor = _agent(domain) if machine else db.get_one(User, reader)
        with (
            scoped_agent_session(db, actor)
            if isinstance(actor, AgentPrincipal)
            else nullcontext()
        ):
            page = service.search_business_terms(
                SearchBusinessTermsInput(query="Boundary"), db, actor
            )
            assert [item.id for item in page.items] == ([] if machine else [ids[51]])
            empty = service.search_business_terms(
                SearchBusinessTermsInput(query="Vocabulary", offset=50), db, actor
            )
            assert not empty.items and empty.pagination.total == 50
            with pytest.raises(HTTPException) as denied:
                service.business_term_service.readable_term_page(db, [ids[50]], actor)
            assert denied.value.status_code == 404


def test_shared_concept_and_private_source(term_world):
    # A local definition does not transfer ownership or reveal private source vocabulary.
    sessions, reader, domain, ids = term_world
    with sessions() as db:
        actor = db.get_one(User, reader)
        local = db.get_one(BusinessTerm, ids[1]).glossary_id
        for source in (ids[0], ids[50]):
            db.add(
                BusinessTerm(
                    glossary_id=local,
                    kind="business_object",
                    referenced_business_concept_id=source,
                    reference_definition="Local description",
                    _name=null(),
                    _definition=null(),
                    _status=null(),
                    _business_term_owner_id=null(),
                    _archived=null(),
                    _current=null(),
                    _version=null(),
                )
            )
        db.flush()
        db.expire_all()
        result = service.search_business_terms(
            SearchBusinessTermsInput(query="Vocabulary 00"), db, actor
        )
        assert len(result.items) == 2
        assert {item.description for item in result.items} == {
            "Local description",
            "Meaning 0",
        }
        for item in result.items:
            assert item.synonyms == ["Synonym 0", "Acronym 0"]
            assert item.owner.display_name == "owner203-0"
        # Search can match a local reference by name. Its private source
        # must still fail the subsequent Term read without exposing its properties.
        with pytest.raises(HTTPException) as denied:
            service.search_business_terms(
                SearchBusinessTermsInput(query="Boundary 50"), db, actor
            )
        assert denied.value.status_code == 404
        assert denied.value.detail == "Business term not found"


@pytest.mark.parametrize("missing", [BusinessTerm, User])
def test_term_page_fails_closed_after_search(term_world, monkeypatch, missing):
    # Simulate the Term or its owner disappearing between search and reauthorization.
    from sqlalchemy.orm import with_loader_criteria

    sessions, reader, domain, ids = term_world
    search = service.search_service.search_marketplace
    with sessions() as db:
        actor = db.get_one(User, reader)

        def after_search(*args, **kwargs):
            result = search(*args, **kwargs)
            assert result.results

            def hide(state):
                # Apply the changed population only to subsequent summary reads.
                state.statement = state.statement.options(
                    with_loader_criteria(missing, missing.id < 0)
                )

            event.listen(db, "do_orm_execute", hide)
            return result

        monkeypatch.setattr(service.search_service, "search_marketplace", after_search)
        with pytest.raises(HTTPException) as stale:
            service.search_business_terms(
                SearchBusinessTermsInput(query="Vocabulary"), db, actor
            )
        assert stale.value.status_code == 404
        assert stale.value.detail == "Business term not found"


def test_glossary_context_prefers_publication_then_draft(term_world):
    # A working copy supplies synonyms only while there is no publication.
    sessions, reader, _, ids = term_world
    with sessions() as db:
        actor = db.get_one(User, reader)
        term = db.get_one(BusinessTerm, ids[0])
        draft = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=2,
            name=term.name,
            definition=term.definition,
            state="draft",
            created_by_id=reader,
        )
        db.add(draft)
        db.flush()
        db.add(
            BusinessTermRevisionProperty(
                revision_id=draft.id,
                ordinal=0,
                name="alternative name",
                value="Working label",
            )
        )
        term.working_revision_id = draft.id

        def context_synonyms() -> list[str]:
            # Exercise the other summary caller, including checked relationship traversal.
            result = service.get_glossary_context(
                "Vocabulary 00", None, None, True, True, 1, db, actor
            )
            assert result.matches[0].term.id == term.id
            return result.matches[0].synonyms

        assert context_synonyms() == ["Synonym 0", "Acronym 0"]
        term.published_revision_id = None
        term.status = "draft"
        assert context_synonyms() == ["Working label"]
        term.working_revision_id = None
        assert context_synonyms() == []


def test_private_glossary_owner_can_read_term(term_world):
    # The Glossary owner retains private access without an administrator role.
    sessions, _, _, ids = term_world
    with sessions() as db:
        term = db.get_one(BusinessTerm, ids[50])
        actor = db.get_one(User, term.glossary.glossary_owner_id)
        result = service.search_business_terms(
            SearchBusinessTermsInput(query="Boundary 50", include_synonyms=False),
            db,
            actor,
        )
        assert [item.id for item in result.items] == [term.id]
        assert result.items[0].synonyms == ["Synonym 50", "Acronym 50"]
