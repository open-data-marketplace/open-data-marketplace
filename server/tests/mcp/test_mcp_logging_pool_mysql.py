"""MCP receipts must complete using the same bounded pool as concurrent business reads."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.orm import sessionmaker

from app.agent import tools
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.core.security import create_session_token
from app.domains.model import Domain
from app.external_agents import service as credentials
from app.external_agents.model import AgentInvocation, ExternalAgent, ExternalAgentToken
from app.external_agents.schemas import ExternalAgentTokenCreate
from app.glossaries.model import Glossary
from app.mcp import audit, service
from app.mcp.mutation_model import UseCaseCreationRequest
from app.mcp.schemas import SearchSourceSystemsInput
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.use_cases import service as use_cases
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCaseWrite
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture
def pooled_caller(monkeypatch, request):
    # Zero overflow makes retaining a business checkout during receipt persistence observable.
    pool_size = getattr(request, "param", 1)
    bounded = create_engine(
        engine.url, pool_size=pool_size, max_overflow=0, pool_timeout=1
    )
    sessions = sessionmaker(bind=bounded, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(service, "SessionLocal", sessions)
    monkeypatch.setattr(tools, "SessionLocal", sessions)
    monkeypatch.setattr(audit, "SessionLocal", sessions)
    name = f"logging-pool-{uuid4().hex}"
    with sessions() as db:
        actor = User(
            username=name, email="pool@example.test", password="unused", role="guest"
        )
        db.add(actor)
        db.commit()
        identifier = actor.id
    try:
        yield sessions, identifier, name
    finally:
        # Remove only this scenario's account and content-free invocation receipts.
        with sessions() as db, db.begin():
            db.execute(delete(AgentInvocation).where(AgentInvocation.username == name))
            db.execute(delete(User).where(User.id == identifier))
        bounded.dispose()


@pytest.mark.parametrize("failure", [None, 403, 500])
def test_one_connection_records_success_and_failure_without_committing_pending_work(
    pooled_caller, failure
):
    # Both denied and unexpected failures must release their transaction before writing a receipt.
    sessions, identifier, name = pooled_caller
    pending = f"pending-{uuid4().hex}"

    def operation(db, actor):
        # A failed invocation can leave pending application data, which must never be committed by logging.
        assert db.scalar(select(User.id).where(User.id == actor.id)) == identifier
        if failure:
            db.add(User(username=pending, email="", password="unused"))
            db.flush()
            if failure == 403:
                raise HTTPException(403, "denied")
            raise RuntimeError("failed operation")
        return "complete"

    def invoke():
        # Use the actual authentication boundary and its normal invocation wrapper.
        return service.run_authenticated(
            create_session_token(identifier), operation, tool_name="pool-read"
        )

    if failure:
        with pytest.raises(HTTPException if failure == 403 else RuntimeError):
            invoke()
    else:
        assert invoke() == "complete"
    with sessions() as db:
        receipt = db.scalar(
            select(AgentInvocation).where(AgentInvocation.username == name)
        )
        assert receipt is not None and receipt.status_code == (failure or 200)
        assert db.scalar(select(User.id).where(User.username == pending)) is None


@pytest.mark.parametrize("pooled_caller", [2], indirect=True)
def test_concurrent_calls_do_not_reserve_extra_connections(pooled_caller):
    # Start as many active reads as there are connections, reproducing the original starvation condition.
    sessions, identifier, name = pooled_caller
    together = Barrier(2)

    def operation(db, actor):
        # Both requests hold a checkout before either attempts to persist its receipt.
        db.scalar(select(User.id).where(User.id == actor.id))
        together.wait(timeout=5)
        return actor.id

    def invoke(_):
        # Each call must finish without needing pool overflow or a larger database connection budget.
        return service.run_authenticated(
            create_session_token(identifier), operation, tool_name="concurrent-read"
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(invoke, range(2))) == [identifier, identifier]
    with sessions() as db:
        receipts = db.scalars(
            select(AgentInvocation).where(AgentInvocation.username == name)
        ).all()
        assert len(receipts) == 2
        assert all(receipt.status_code == 200 for receipt in receipts)


def test_native_agent_tools_release_their_checkout_too(pooled_caller):
    # Native tools share the receipt implementation and must work with a single-connection pool.
    sessions, identifier, name = pooled_caller
    sources, response = tools.source_system_search(
        SearchSourceSystemsInput(source_system_name=uuid4().hex, limit=1),
        RetrievalContext(principal_id=identifier),
    )
    assert not sources and not response.items
    with sessions() as db:
        receipt = db.scalar(
            select(AgentInvocation).where(AgentInvocation.username == name)
        )
        assert receipt is not None and receipt.tool_name == "source_system_search"


@pytest.fixture
def pooled_term(pooled_caller):
    # Publish a public term with a synonym, using only the current migrated schema.
    sessions, identifier, name = pooled_caller
    with sessions() as db, db.begin():
        domain = Domain(
            name=name, description="Pool test", functional_owner_id=identifier
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name=name,
            description="Public vocabulary",
            domain_id=domain.id,
            glossary_owner_id=identifier,
            status="public",
        )
        db.add(glossary)
        db.flush()
        term = BusinessTerm(
            name="Policyholder",
            definition="The person who holds the policy.",
            status="published",
            glossary_id=glossary.id,
            business_term_owner_id=identifier,
        )
        db.add(term)
        db.flush()
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            name=term.name,
            definition=term.definition,
            state="published",
            created_by_id=identifier,
        )
        db.add(revision)
        db.flush()
        term.published_revision_id = revision.id
        db.add(
            BusinessTermRevisionProperty(
                revision_id=revision.id,
                ordinal=0,
                name="synonym",
                value="Insured person",
            )
        )
    try:
        yield term.id, glossary.id
    finally:
        # Break revision references before removing only this test's vocabulary records.
        with sessions() as db, db.begin():
            db.get_one(BusinessTerm, term.id).published_revision_id = None
            db.flush()
            db.execute(
                delete(BusinessTermRevisionProperty).where(
                    BusinessTermRevisionProperty.revision_id == revision.id
                )
            )
            db.execute(
                delete(BusinessTermRevision).where(
                    BusinessTermRevision.id == revision.id
                )
            )
            db.execute(delete(BusinessTerm).where(BusinessTerm.id == term.id))
            db.execute(delete(Glossary).where(Glossary.id == glossary.id))
            db.execute(delete(Domain).where(Domain.id == domain.id))


def test_native_business_term_details_and_receipt_share_one_connection(
    pooled_caller, pooled_term
):
    # The real detail path must return revision content and durably log it without pool overflow.
    sessions, identifier, name = pooled_caller
    term_id, glossary_id = pooled_term
    sources, response = tools.details(
        Entity.BUSINESS_TERM, term_id, RetrievalContext(principal_id=identifier)
    )
    assert len(sources) == 1 and sources[0].entity_id == term_id
    assert sources[0].name == "Policyholder"
    assert response == {
        "synonyms": ["Insured person"],
        "glossary": {"id": glossary_id, "name": name},
    }
    with sessions() as db:
        receipt = db.scalar(
            select(AgentInvocation).where(AgentInvocation.username == name)
        )
        assert receipt is not None and receipt.tool_name == "business_term_get"
        assert receipt.status_code == 200


@pytest.fixture
def receipt_agent(pooled_caller):
    # Give the test its own deletable authority records, independent of the rest of the catalogue.
    sessions, identifier, name = pooled_caller
    with sessions() as db:
        actor = db.get_one(User, identifier)
        actor.role = "admin"
        domain = Domain(
            name=name, description="Receipt race", functional_owner_id=identifier
        )
        db.add(domain)
        db.commit()
        token, secret = credentials.create_token(
            db,
            actor,
            ExternalAgentTokenCreate(
                name=name,
                description="Receipt race",
                domain_id=domain.id,
                permissions=["data_asset_search"],
            ),
        )
        identity = token.agent_id, token.id, domain.id
    try:
        yield identity, secret
    finally:
        # Historical receipts have no live-record dependencies; remove only this fixture's records.
        agent_id, credential_id, domain_id = identity
        with sessions() as db, db.begin():
            db.execute(
                delete(AgentInvocation).where(AgentInvocation.agent_id == agent_id)
            )
            db.execute(
                delete(ExternalAgentToken).where(ExternalAgentToken.id == credential_id)
            )
            db.execute(delete(ExternalAgent).where(ExternalAgent.id == agent_id))
            db.execute(delete(Domain).where(Domain.id == domain_id))


@pytest.mark.parametrize("pooled_caller", [2], indirect=True)
@pytest.mark.parametrize("removed", ["credential", "agent", "domain"])
@pytest.mark.parametrize("timing", ["during", "after"])
@pytest.mark.parametrize("failure", [None, 403, 500])
def test_deleted_caller_records_preserve_result_and_receipt(
    pooled_caller, receipt_agent, removed, timing, failure
):
    # Deletion on another transaction must neither replace an operation's result nor erase attribution.
    sessions, _identifier, name = pooled_caller
    (agent_id, credential_id, domain_id), secret = receipt_agent
    correlation = uuid4().hex

    def remove_caller():
        # Complete the administrator's deletion before the in-flight operation writes its receipt.
        with sessions() as db, db.begin():
            if removed in {"credential", "agent"}:
                db.execute(
                    delete(ExternalAgentToken).where(
                        ExternalAgentToken.id == credential_id
                    )
                )
            if removed == "agent":
                db.execute(delete(ExternalAgent).where(ExternalAgent.id == agent_id))
            if removed == "domain":
                db.execute(delete(Domain).where(Domain.id == domain_id))

    def operation(db, caller):
        # The operation keeps its authenticated snapshot even when current authority is removed.
        assert caller.credential_id == credential_id
        if timing == "during":
            remove_caller()
        if failure == 403:
            raise HTTPException(403, "Denied operation")
        if failure == 500:
            raise RuntimeError("Failed operation")
        return "Completed operation"

    def invoke():
        # Exercise the real bearer authentication, operation and separate durable logging boundary.
        return service.run_authenticated(
            None,
            operation,
            f"Bearer {secret}",
            tool_name="data_asset_search",
            correlation_id=correlation,
        )

    if failure:
        with pytest.raises(
            HTTPException if failure == 403 else RuntimeError,
            match="Denied operation" if failure == 403 else "Failed operation",
        ):
            invoke()
    else:
        assert invoke() == "Completed operation"
    if timing == "after":
        remove_caller()
    with sessions() as db:
        receipt = db.scalars(
            select(AgentInvocation).where(AgentInvocation.correlation_id == correlation)
        ).one()
        assert (receipt.agent_id, receipt.credential_id, receipt.domain_id) == (
            agent_id,
            credential_id,
            domain_id,
        )
        assert receipt.agent_name == name and receipt.caller_kind == "agent"
        assert receipt.status_code == (failure or 200)
        assert (
            receipt.outcome
            == {None: "succeeded", 403: "denied", 500: "failed"}[failure]
        )
    # Removing authority still blocks the next request, even though the completed call keeps its receipt.
    with pytest.raises(HTTPException) as denied:
        service.run_authenticated(
            None,
            lambda *_: pytest.fail("Deleted caller executed a new operation"),
            f"Bearer {secret}",
            tool_name="data_asset_search",
        )
    assert denied.value.status_code == 401


def test_deleted_credential_keeps_historical_attribution(pooled_caller, receipt_agent):
    # Snapshot attribution survives credential deletion independently of live authorization.
    sessions, _identifier, _name = pooled_caller
    (_agent_id, credential_id, _domain_id), secret = receipt_agent
    correlation = uuid4().hex
    service.run_authenticated(
        None,
        lambda *_: None,
        f"Bearer {secret}",
        tool_name="data_asset_search",
        correlation_id=correlation,
    )
    with sessions() as db, db.begin():
        db.execute(
            delete(ExternalAgentToken).where(ExternalAgentToken.id == credential_id)
        )
    with sessions() as db:
        receipt = db.scalars(
            select(AgentInvocation).where(AgentInvocation.correlation_id == correlation)
        ).one()
        assert receipt.credential_id == credential_id


@pytest.fixture
def mutation_caller(pooled_caller):
    # Use an authorized caller with a private Domain and clean only this scenario's durable mutation records.
    sessions, identifier, name = pooled_caller
    with sessions() as db, db.begin():
        db.get_one(User, identifier).role = "admin"
        db.add(
            User(username=name + "-other", email="", password="unused", role="guest")
        )
        domain = Domain(
            name=name, description="Mutation receipt", functional_owner_id=identifier
        )
        db.add(domain)
        db.flush()
        domain_id = domain.id
    data = UseCaseWrite(
        name=name,
        description="Mutation retry",
        business_objective="Exactly one",
        type="offensive",
        domain_id=domain_id,
        use_case_owner_id=identifier,
    )
    try:
        yield sessions, identifier, data
    finally:
        # Retry references intentionally survive ordinary resource deletion; only test-owned rows are removed here.
        with sessions() as db, db.begin():
            db.execute(
                delete(UseCaseCreationRequest).where(
                    UseCaseCreationRequest.use_case_id.in_(
                        select(UseCase.id).where(UseCase.domain_id == domain_id)
                    ),
                )
            )
            db.execute(delete(UseCase).where(UseCase.domain_id == domain_id))
            db.execute(delete(Domain).where(Domain.id == domain_id))
            db.execute(delete(User).where(User.username == data.name + "-other"))


def invoke_creation(identifier, data, request_id, operation=None):
    # Exercise the real session resolver, domain policy, mutation transaction and receipt wrapper.
    return service.run_authenticated(
        create_session_token(identifier),
        operation
        or (
            lambda db, actor: service.create_use_case(
                data, db, actor, request_id=request_id
            )
        ),
        tool_name="use_case_create",
    )


def test_committed_creation_and_retry_ignore_independent_receipt_outage(
    mutation_caller, monkeypatch
):
    # A successful mutation never uses the independent logger, even when a response-loss retry recovers its result.
    sessions, identifier, data = mutation_caller
    unavailable = Mock(side_effect=RuntimeError("receipt writer unavailable"))
    monkeypatch.setattr(audit, "SessionLocal", unavailable)
    key = uuid4()
    first = invoke_creation(identifier, data, key)
    recovered = invoke_creation(identifier, data, key)
    assert recovered.id == first.id
    unavailable.assert_not_called()
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCase)
                .where(UseCase.name == data.name)
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCaseCreationRequest)
                .where(UseCaseCreationRequest.caller_id == identifier)
            )
            == 1
        )
        receipts = db.scalars(
            select(AgentInvocation).where(AgentInvocation.username == data.name)
        ).all()
        assert len(receipts) == 2 and all(
            row.outcome == "succeeded" for row in receipts
        )


def test_receipt_insert_failure_rolls_back_business_and_retry_reference(
    mutation_caller,
):
    # Losing required receipt storage prevents business commit; restoring it permits exactly one creation.
    sessions, identifier, data = mutation_caller
    key = uuid4()

    def fail_receipt(_mapper, _connection, row):
        # Keep failure receipts available to demonstrate that logging never commits the failed Use Case.
        if row.username == data.name and row.status_code == 200:
            raise RuntimeError("required receipt unavailable")

    event.listen(AgentInvocation, "before_insert", fail_receipt)
    try:
        with pytest.raises(RuntimeError, match="required receipt unavailable"):
            invoke_creation(identifier, data, key)
    finally:
        event.remove(AgentInvocation, "before_insert", fail_receipt)
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCase)
                .where(UseCase.name == data.name)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCaseCreationRequest)
                .where(UseCaseCreationRequest.caller_id == identifier)
            )
            == 0
        )
        receipt = db.scalars(
            select(AgentInvocation).where(AgentInvocation.username == data.name)
        ).one()
        assert receipt.outcome == "failed"
    first = invoke_creation(identifier, data, key)
    assert invoke_creation(identifier, data, key).id == first.id


@pytest.mark.parametrize("timing", ["before_commit", "after_commit"])
def test_cancelled_mutation_can_recover_without_duplicate_work(mutation_caller, timing):
    # Cancellation cannot strand a committed mutation without a receipt; an uncommitted attempt is rolled back.
    sessions, identifier, data = mutation_caller
    key = uuid4()
    saved_ids = []

    def cancelled(db, actor):
        # The two boundaries model cancellation before durable work and after a lost successful response.
        if timing == "before_commit":
            use_cases.create_use_case(data, db, actor, commit=False)
            db.flush()
        else:
            saved_ids.append(
                service.create_use_case(data, db, actor, request_id=key).id
            )
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        invoke_creation(identifier, data, key, cancelled)
    recovered = invoke_creation(identifier, data, key)
    if saved_ids:
        assert recovered.id == saved_ids[0]
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCase)
                .where(UseCase.name == data.name)
            )
            == 1
        )
        receipts = db.scalars(
            select(AgentInvocation).where(AgentInvocation.username == data.name)
        ).all()
        assert len(receipts) == 2
        assert {row.outcome for row in receipts} == (
            {"succeeded"} if saved_ids else {"failed", "succeeded"}
        )


def test_response_failure_after_commit_reports_committed_and_recovers(mutation_caller):
    # A serialization/assembly error cannot be represented as an unperformed mutation after the database commits.
    _sessions, identifier, data = mutation_caller
    key = uuid4()
    saved_ids = []

    def response_failure(db, actor):
        saved_ids.append(service.create_use_case(data, db, actor, request_id=key).id)
        raise RuntimeError("response construction failed")

    with pytest.raises(HTTPException) as error:
        invoke_creation(identifier, data, key, response_failure)
    detail: object = error.value.detail
    assert isinstance(detail, dict)
    assert detail.get("code") == "mutation_committed"
    assert detail.get("outcome") == "committed"
    assert invoke_creation(identifier, data, key).id == saved_ids[0]


def test_retry_key_rejects_changed_input_and_rechecks_current_authority(
    mutation_caller,
):
    # Knowing a prior key grants neither permission to change its intent nor permanent creation authority.
    sessions, identifier, data = mutation_caller
    key = uuid4()
    invoke_creation(identifier, data, key)
    with pytest.raises(HTTPException) as conflict:
        invoke_creation(
            identifier, data.model_copy(update={"name": "Changed intent"}), key
        )
    assert conflict.value.status_code == 409
    with sessions() as db, db.begin():
        db.get_one(User, identifier).role = "guest"
        other = db.scalars(
            select(User).where(User.username == data.name + "-other")
        ).one()
        db.get_one(Domain, data.domain_id).functional_owner_id = other.id
    with pytest.raises(HTTPException) as denied:
        invoke_creation(identifier, data, key)
    assert denied.value.status_code == 403
    with sessions() as db:
        receipts = db.scalars(
            select(AgentInvocation).where(AgentInvocation.username == data.name)
        ).all()
        assert [row.outcome for row in receipts].count("denied") == 2


@pytest.mark.parametrize("pooled_caller", [2], indirect=True)
def test_concurrent_creation_retries_share_one_result(mutation_caller, monkeypatch):
    # Stable-caller locking serializes identical intents across independent worker sessions.
    sessions, identifier, data = mutation_caller
    key = uuid4()
    together = Barrier(2)
    resolve = service.resolve_principal

    def authenticated(db, cookie, authorization):
        # Establish both authentication snapshots before either worker may acquire the caller's mutation lock.
        actor = resolve(db, cookie, authorization)
        together.wait(timeout=5)
        return actor

    monkeypatch.setattr(service, "resolve_principal", authenticated)

    def create(_):
        # Recover the same result even though the losing worker's consistent-read snapshot predates creation.
        return invoke_creation(identifier, data, key).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, range(2)))
    assert results[0] == results[1]
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCase)
                .where(UseCase.name == data.name)
            )
            == 1
        )


def test_creation_keys_are_scoped_to_the_stable_caller(mutation_caller):
    # A different caller's identical UUID is a separate intent, not access to another caller's mutation.
    sessions, identifier, data = mutation_caller
    with sessions() as db, db.begin():
        other = db.scalars(
            select(User).where(User.username == data.name + "-other")
        ).one()
        other.role = "admin"
        other_id = other.id
    key = uuid4()
    first = invoke_creation(identifier, data, key)
    second = invoke_creation(other_id, data, key)
    assert first.id != second.id


def test_deleted_result_never_recycles_a_consumed_creation_key(mutation_caller):
    # Durable intent references remain authoritative even when the original metadata has been removed.
    sessions, identifier, data = mutation_caller
    key = uuid4()
    saved = invoke_creation(identifier, data, key)
    with sessions() as db, db.begin():
        db.execute(delete(UseCase).where(UseCase.id == saved.id))
    with pytest.raises(HTTPException) as gone:
        invoke_creation(identifier, data, key)
    assert gone.value.status_code == 404
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(UseCase)
                .where(UseCase.name == data.name)
            )
            == 0
        )
        # This scenario removed its resource; remove the orphaned test-only retry reference explicitly.
        db.execute(
            delete(UseCaseCreationRequest).where(
                UseCaseCreationRequest.caller_id == identifier
            )
        )
        db.commit()


def test_agent_retry_survives_credential_rotation(pooled_caller, receipt_agent):
    # Retry ownership follows the independent agent, never its credential or the issuing administrator.
    sessions, identifier, name = pooled_caller
    (agent_id, credential_id, domain_id), secret = receipt_agent
    with sessions() as db, db.begin():
        agent = db.get_one(ExternalAgent, agent_id)
        agent.domain_role = "steward"
        agent.permissions = ["use_case_create"]
    data = UseCaseWrite(
        name=name,
        description="Agent intent",
        business_objective="Recover once",
        type="offensive",
        domain_id=domain_id,
        use_case_owner_id=identifier,
    )
    key = uuid4()
    saved_ids = []
    rotated_id = None
    try:

        def create(credential):
            # Both credentials run normal authentication, tool grants and exact-domain creation policy.
            return service.run_authenticated(
                None,
                lambda db, actor: service.create_use_case(
                    data, db, actor, request_id=key
                ),
                f"Bearer {credential}",
                tool_name="use_case_create",
            )

        first = create(secret)
        saved_ids.append(first.id)
        with sessions() as db:
            rotated, replacement = credentials.rotate_token(
                db, db.get_one(User, identifier), credential_id
            )
            rotated_id = rotated.id
        assert create(replacement).id == first.id
        with pytest.raises(HTTPException) as revoked:
            create(secret)
        assert revoked.value.status_code == 401
        with sessions() as db:
            request = db.scalars(
                select(UseCaseCreationRequest).where(
                    UseCaseCreationRequest.caller_kind == "agent",
                    UseCaseCreationRequest.caller_id == agent_id,
                )
            ).one()
            assert request.use_case_id == first.id
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(UseCase)
                    .where(UseCase.id.in_(saved_ids))
                )
                == 1
            )
    finally:
        # Clean only the retry identity, resource and extra credential created by this scenario.
        with sessions() as db, db.begin():
            db.execute(
                delete(UseCaseCreationRequest).where(
                    UseCaseCreationRequest.caller_kind == "agent",
                    UseCaseCreationRequest.caller_id == agent_id,
                )
            )
            db.execute(delete(UseCase).where(UseCase.id.in_(saved_ids)))
            if rotated_id is not None:
                db.execute(
                    delete(ExternalAgentToken).where(
                        ExternalAgentToken.id == rotated_id
                    )
                )


@pytest.mark.parametrize("pooled_caller", [2], indirect=True)
def test_concurrent_agent_retries_recover_a_newly_scoped_result(
    pooled_caller, receipt_agent, monkeypatch
):
    # A caller-owned creation must become readable on recovery even when both agent scopes predate its commit.
    sessions, identifier, name = pooled_caller
    (agent_id, _credential_id, domain_id), secret = receipt_agent
    with sessions() as db, db.begin():
        actor = db.get_one(ExternalAgent, agent_id)
        actor.domain_role = "steward"
        actor.permissions = ["use_case_create"]
    data = UseCaseWrite(
        name=name,
        description="Concurrent agent intent",
        business_objective="Recover once",
        type="offensive",
        domain_id=domain_id,
        use_case_owner_id=identifier,
    )
    key = uuid4()
    together = Barrier(2)
    resolve = service.resolve_principal

    def authenticated(db, cookie, authorization):
        # Both repeatable-read snapshots are established before either scoped creation begins.
        actor = resolve(db, cookie, authorization)
        together.wait(timeout=5)
        return actor

    monkeypatch.setattr(service, "resolve_principal", authenticated)

    def create(_):
        # Each worker still applies normal grants, exact-domain scope and resource-level creation rules.
        return service.run_authenticated(
            None,
            lambda db, actor: service.create_use_case(data, db, actor, request_id=key),
            f"Bearer {secret}",
            tool_name="use_case_create",
        ).id

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, range(2)))
        assert results[0] == results[1]
    finally:
        # Also clean a winning commit when a losing worker cannot recover it; no external data is touched.
        with sessions() as db, db.begin():
            db.execute(
                delete(UseCaseCreationRequest).where(
                    UseCaseCreationRequest.caller_kind == "agent",
                    UseCaseCreationRequest.caller_id == agent_id,
                )
            )
            db.execute(delete(UseCase).where(UseCase.domain_id == domain_id))
