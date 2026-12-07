"""Governed access reviews are atomic and retryable on isolated PostgreSQL 8."""

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.data_use_contracts import access_request_service as service
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import DataUseContractCreate
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.duc_catalogue_fixtures import populate_products

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@dataclass
class World:
    db: Session
    actor: User
    owner: User
    product: DataProduct
    case: UseCase
    data: DataUseContractCreate


@pytest.fixture
def world():
    # Committed immutable submission history is retained only in a dedicated opt-in schema.
    if (
        not (engine.url.database or "").endswith("_duc_submission_test")
        or os.environ.get("RUN_DUC_SUBMISSION_TESTS") != "1"
    ):
        pytest.skip(
            "requires dedicated _duc_submission_test and RUN_DUC_SUBMISSION_TESTS=1"
        )
    with SessionLocal() as db:
        key = uuid4().hex
        actor = User(
            username=f"access-{key}", email="requester@example.test", password="unused"
        )
        owner = User(
            username=f"owner-{key}", email="owner@example.test", password="unused"
        )
        db.add_all([actor, owner])
        db.flush()
        domain = Domain(
            name=key, description="Access request testing", functional_owner_id=actor.id
        )
        db.add(domain)
        db.flush()
        case = UseCase(
            name="Review scenario",
            description="",
            business_objective="Assess risk",
            type="offensive",
            domain_id=domain.id,
            use_case_owner_id=actor.id,
        )
        product = DataProduct(
            name="Reviewed product",
            definition="Test metadata",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domain.id,
            data_product_owner_id=owner.id,
            certification_status=False,
        )
        db.add_all([case, product])
        db.flush()
        populate_products(db, [product])
        db.commit()
        activity = UseCaseActivity(
            use_case=case, name="Test activity", description="Use data in this scenario"
        )
        db.add(activity)
        # Request workers and authenticated API sessions must see the saved Use Case Activity.
        db.commit()
        data = DataUseContractCreate(
            use_case_activity_id=activity.id,
            data_product_ids=[product.id],
            purpose="Assess portfolio risk",
            justification="Support business decisions",
            start_date=date(2026, 10, 21),
        )
        try:
            yield World(db, actor, owner, product, case, data)
        finally:
            db.rollback()
            # Do not delete committed revisions or their referenced identities; this private schema retains test evidence.


def count_contracts(world):
    # Only contracts for the synthetic scenario belong to this test.
    return world.db.scalar(
        select(func.count())
        .select_from(DataUseContract)
        .where(DataUseContract.use_case_id == world.case.id)
    )


def test_review_then_submit_replays_across_sessions(world):
    # Preparation saves intent without creating owner tasks; confirmation creates them once.
    key = uuid4()
    prepared = service.prepare(world.data, key, world.db, world.actor)
    assert prepared.state == "review_required" and prepared.contract_id is None
    assert prepared.summary.products[0].owner_id == world.owner.id
    assert count_contracts(world) == 0
    assert service.prepare(world.data, key, world.db, world.actor).id == prepared.id
    submitted = service.submit(key, world.db, world.actor)
    assert submitted.status == "proposed" and not submitted.access_provisioned
    assert submitted.reference == f"DUC-{submitted.contract_id:04d}"
    assert submitted.contract_url == f"#data-use-contracts/{submitted.contract_id}"
    with SessionLocal() as second:
        actor = second.get(User, world.actor.id)
        assert actor is not None
        replay = service.submit(key, second, actor)
        assert replay.contract_id == submitted.contract_id
        approvals = list(
            second.scalars(
                select(DataUseContractDataProduct).where(
                    DataUseContractDataProduct.data_use_contract_id
                    == submitted.contract_id
                )
            )
        )
        assert len(approvals) == 1
        assert approvals[0].data_product_owner_id == world.owner.id
        assert approvals[0].approval_status == "pending"
    world.db.rollback()
    assert count_contracts(world) == 1


def test_scope_keys_and_requester_isolation(world):
    # Reusing keys cannot replace reviewed usage or expose it to another catalogue reader.
    key = uuid4()
    prepared = service.prepare(world.data, key, world.db, world.actor)
    with pytest.raises(HTTPException) as conflict:
        service.prepare(
            world.data.model_copy(update={"purpose": "Different purpose"}),
            key,
            world.db,
            world.actor,
        )
    assert conflict.value.status_code == 409
    for operation in [
        lambda: service.read_review(prepared.id, world.db, world.owner),
        lambda: service.submit(key, world.db, world.owner),
    ]:
        with pytest.raises(HTTPException) as denied:
            operation()
        assert denied.value.status_code == 404
    assert count_contracts(world) == 0


def test_owner_changes_require_new_review(world):
    # An approval owner cannot silently change between review and confirmation.
    key = uuid4()
    service.prepare(world.data, key, world.db, world.actor)
    world.product.data_product_owner_id = world.actor.id
    world.db.commit()
    with pytest.raises(HTTPException) as changed:
        service.submit(key, world.db, world.actor)
    assert changed.value.status_code == 409 and count_contracts(world) == 0
    replacement = service.prepare(world.data, uuid4(), world.db, world.actor)
    assert replacement.summary.products[0].owner_id == world.actor.id


def test_submission_rolls_back_contract_and_receipt_together(world, monkeypatch):
    # A crash after staging approvals must not leave a contract without its retry receipt.
    key = uuid4()
    prepared = service.prepare(world.data, key, world.db, world.actor)
    create = service.contracts.add_data_use_contract

    def fail(*args):
        # Simulate failure after database inserts, before the coordinating commit.
        create(*args)
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(service.contracts, "add_data_use_contract", fail)
    with pytest.raises(RuntimeError):
        service.submit(key, world.db, world.actor)
    assert count_contracts(world) == 0
    assert service.read_review(prepared.id, world.db, world.actor).submitted_at is None
    monkeypatch.setattr(service.contracts, "add_data_use_contract", create)
    assert service.submit(key, world.db, world.actor).state == "submitted"


def test_parallel_confirmations_share_one_contract(world):
    # Competing connections serialize on the saved review instead of duplicating approvals.
    key = uuid4()
    service.prepare(world.data, key, world.db, world.actor)
    actor_id = world.actor.id
    world.db.rollback()

    def confirm(_):
        # Each worker owns its actor lookup and session for the entire submission.
        with SessionLocal() as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            return service.submit(key, db, actor).contract_id

    with ThreadPoolExecutor(max_workers=2) as workers:
        contracts = list(workers.map(confirm, range(2)))
    assert contracts[0] == contracts[1] and count_contracts(world) == 1


def test_parallel_direct_submission_keys_share_one_initial_revision(world):
    # Direct REST retry keys serialize independently of the reviewed-request workflow.
    from app.data_use_contracts.models import DataUseContractRevision

    key, actor_id = uuid4(), world.actor.id
    world.db.rollback()

    def submit(_index):
        # Each worker owns its own connection and identity while the server allocates exactly one root.
        with SessionLocal() as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            return service.contracts.create_data_use_contract(
                world.data, db, actor, request_key=key
            ).id

    with ThreadPoolExecutor(max_workers=2) as workers:
        contracts = list(workers.map(submit, range(2)))
    assert contracts[0] == contracts[1] and count_contracts(world) == 1
    with SessionLocal() as db:
        assert list(
            db.scalars(
                select(DataUseContractRevision.revision_number).where(
                    DataUseContractRevision.data_use_contract_id == contracts[0]
                )
            )
        ) == [1]


def test_review_api_requires_confirmation_and_uses_saved_scope(world):
    # The UI can confirm only its own saved request and cannot inject new contract fields.
    key = uuid4()
    prepared = service.prepare(world.data, key, world.db, world.actor)
    app.dependency_overrides[get_current_user] = lambda: world.actor
    try:
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        path = f"/data-use-contract-access-requests/{prepared.id}"
        assert client.get(path).status_code == 200
        assert (
            client.post(
                path + "/submit", json={"request_key": str(key), "confirmed": False}
            ).status_code
            == 422
        )
        assert (
            client.post(
                path + "/submit",
                json={"request_key": str(uuid4()), "confirmed": True},
            ).status_code
            == 409
        )
        submitted = client.post(
            path + "/submit", json={"request_key": str(key), "confirmed": True}
        )
        assert submitted.status_code == 200, submitted.text
        replay = client.post(
            path + "/submit", json={"request_key": str(key), "confirmed": True}
        )
        assert replay.json()["contract_id"] == submitted.json()["contract_id"]
        app.dependency_overrides[get_current_user] = lambda: world.owner
        assert client.get(path).status_code == 404
        assert (
            client.post(
                path + "/submit", json={"request_key": str(key), "confirmed": True}
            ).status_code
            == 404
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_parallel_preparations_share_one_saved_review(world):
    # Concurrent model retries may race before a key exists, but only one review is saved.
    key, actor_id, data = uuid4(), world.actor.id, world.data
    world.db.rollback()

    def prepare(_):
        # Isolate each preparation's transaction and authenticated actor lookup.
        with SessionLocal() as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            return service.prepare(data, key, db, actor).id

    with ThreadPoolExecutor(max_workers=2) as workers:
        identities = list(workers.map(prepare, range(2)))
    assert identities[0] == identities[1]
    assert count_contracts(world) == 0


def test_revision_contract_cannot_be_removed_or_recreated_by_retry(world):
    # Automatically captured consumer evidence prevents deletion; retry still returns its original governed contract.
    key = uuid4()
    service.prepare(world.data, key, world.db, world.actor)
    submitted = service.submit(key, world.db, world.actor)
    with pytest.raises(DBAPIError):
        world.db.execute(
            delete(DataUseContract).where(DataUseContract.id == submitted.contract_id)
        )
    world.db.rollback()
    assert (
        service.submit(key, world.db, world.actor).contract_id == submitted.contract_id
    )
    assert count_contracts(world) == 1


def test_native_preparation_is_retryable_per_turn_and_requester_scoped(world):
    # A fresh user turn can replace an outdated review without exposing anyone else's intent.
    from app.agent.tools import prepare_access_request
    from app.data_use_contracts.access_request_model import AccessRequestReview
    from app.semantic_index.retrieval.schemas import RetrievalContext
    from tests.agent.test_agent import state

    context = state()
    context.principal = RetrievalContext(principal_id=world.actor.id)
    context.request_id = "first-turn"
    context.question = "Can you tell me what access would involve?"
    reviews = (
        select(func.count())
        .select_from(AccessRequestReview)
        .where(AccessRequestReview.requester_id == world.actor.id)
    )
    before = world.db.scalar(reviews)
    with pytest.raises(HTTPException, match="422"):
        prepare_access_request(world.data, context)
    assert world.db.scalar(reviews) == before
    context.question = (
        f"Save this access request review\n```json\n{world.data.model_dump_json()}\n```"
    )
    first = prepare_access_request(world.data, context)
    second = prepare_access_request(world.data, context)
    assert first == second and first[0].entity_type == "access_request"
    assert first[0].url == f"#access-requests/{first[0].entity_id}"
    context.request_id = "second-turn"
    fresh = prepare_access_request(world.data, context)
    assert fresh[0].entity_id != first[0].entity_id
    assert count_contracts(world) == 0


def test_mcp_http_prepares_confirms_and_replays_authenticated_request(world):
    # Exercise the actual MCP protocol and signed session, not only the Python adapter.
    import json

    from app.core.security import create_session_token
    from app.mcp.tools import mcp

    def body(response):
        # Streamable HTTP may encode its JSON-RPC response as JSON or an SSE data frame.
        assert response.status_code == 200, response.text
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return json.loads(
            next(
                line[6:]
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        )

    headers = {"Accept": "application/json, text/event-stream"}
    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        initialized = client.post(
            "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "access-request-test", "version": "1"},
                },
            },
        )
        body(initialized)
        headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        key = str(uuid4())
        arguments = {
            "input": {
                "request_key": key,
                "information": world.data.model_dump(mode="json"),
            }
        }
        denied = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "data_product_execute_access_request",
                        "arguments": arguments,
                    },
                },
            )
        )
        assert denied["result"]["isError"] is True
        client.cookies.set(
            "marketplace_session",
            create_session_token(
                world.actor.id, session_version=world.actor.session_version
            ),
        )
        prepared = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "data_product_execute_access_request",
                        "arguments": arguments,
                    },
                },
            )
        )
        assert not prepared["result"].get("isError"), prepared
        assert prepared["result"]["structuredContent"]["state"] == "review_required"
        assert count_contracts(world) == 0
        arguments = {
            "input": {"action": "submit", "request_key": key, "confirmed": True}
        }
        receipts = []
        for identifier in (4, 5):
            response = body(
                client.post(
                    "/",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": identifier,
                        "method": "tools/call",
                        "params": {
                            "name": "data_product_execute_access_request",
                            "arguments": arguments,
                        },
                    },
                )
            )
            assert not response["result"].get("isError"), response
            receipts.append(response["result"]["structuredContent"])
        assert receipts[0]["contract_id"] == receipts[1]["contract_id"]
        assert (
            receipts[0]["status"] == "proposed"
            and receipts[0]["access_provisioned"] is False
        )
    world.db.rollback()
    assert count_contracts(world) == 1
