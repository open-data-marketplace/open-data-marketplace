"""Committed API-service races remain isolated from ordinary catalogue-count regressions."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.revision_schemas import DraftRevisionRequest
from app.data_use_contracts.revision_service import RevisionService
from app.domains.model import Domain
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.data_use_contracts.test_data_use_contracts_mysql import World
from tests.data_use_contracts.test_duc_revision_api_mysql import catalogue, owner_draft

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_duc_api_concurrency_test")
    or os.environ.get("RUN_DUC_API_CONCURRENCY_TEST") != "1",
    reason="requires dedicated _duc_api_concurrency_test and RUN_DUC_API_CONCURRENCY_TEST=1",
)


@pytest.mark.parametrize("same_request", [False, True])
def test_draft_race_detects_stale_state_and_deduplicates_identical_requests(
    same_request: bool,
) -> None:
    # Committed setup is intentionally retained as immutable history only in this dedicated database.
    with Session(engine, expire_on_commit=False) as db:
        key = uuid4().hex
        requester = User(username=key, password="unused", email="")
        owner = User(username=f"owner-{key}", password="unused", email="")
        db.add_all([requester, owner])
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=requester.id)
        db.add(domain)
        db.flush()
        case = UseCase(
            name=key,
            description="",
            business_objective="Concurrent review",
            type="offensive",
            use_case_owner_id=requester.id,
            domain_id=domain.id,
        )
        products = [
            DataProduct(
                name=f"{key}-{index}",
                definition="",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=user.id,
                domain_id=domain.id,
                certification_status=False,
            )
            for index, user in enumerate((owner, requester))
        ]
        db.add_all([case, *products])
        db.flush()
        contract = DataUseContract(
            use_case_activity=UseCaseActivity(
                use_case=case,
                name="Test activity",
                description="Use data in this scenario",
            ),
            requested_by=requester,
            purpose="Concurrent request",
            justification="Test safe writes",
            start_date=date(2026, 1, 1),
            data_products=[
                DataUseContractDataProduct(
                    data_product=product,
                    data_product_owner_id=product.data_product_owner_id,
                )
                for product in products
            ],
        )
        db.add(contract)
        db.flush()
        rw = catalogue(World(db, requester, owner, case, products, contract))
        initial = (
            RevisionService(db, requester, rw.runtime)
            .draft(contract.id, rw.initial)
            .revision
        )
        data = owner_draft(rw, initial.id)
        owner_id, contract_id, runtime = owner.id, contract.id, rw.runtime
    requests = [data.model_copy(deep=True), data.model_copy(deep=True)]
    if not same_request:
        requests[1].idempotency_key = uuid4()
        requests[1].change_summary = "A different concurrent intent"
    barrier = Barrier(2)

    def worker(proposal: DraftRevisionRequest) -> tuple[int, int | None]:
        # Each request owns its Session; only the durable DUC lock coordinates the race.
        with Session(engine, expire_on_commit=False) as db:
            actor = db.get(User, owner_id)
            assert actor is not None
            barrier.wait(timeout=20)
            try:
                result = RevisionService(db, actor, runtime).draft(
                    contract_id, proposal
                )
                return (201 if result.created else 200, result.revision.id)
            except HTTPException as error:
                return error.status_code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, requests))
    assert sorted(status for status, _identity in results) == (
        [200, 201] if same_request else [201, 409]
    )
    if same_request:
        assert results[0][1] == results[1][1]
    with Session(engine) as db:
        rows = list(
            db.scalars(
                select(DataUseContractRevision)
                .where(DataUseContractRevision.data_use_contract_id == contract_id)
                .order_by(DataUseContractRevision.revision_number)
            )
        )
        assert [row.revision_number for row in rows] == [1, 2]
        assert rows[1].parent_revision_id == rows[0].id
        contract = db.get(DataUseContract, contract_id)
        assert contract is not None and contract.current_revision_id == rows[1].id
    with Session(engine) as waiting, Session(engine) as deciding:
        # An already-open review transaction must see final review closure rather than its old snapshot.
        assignment = waiting.scalar(
            select(DataUseContractDataProduct).where(
                DataUseContractDataProduct.data_use_contract_id == contract_id,
                DataUseContractDataProduct.data_product_owner_id == owner_id,
            )
        )
        assert assignment is not None and assignment.approval_status == "pending"
        completed = deciding.get(DataUseContractDataProduct, assignment.id)
        assert completed is not None
        completed.approval_status = "approved"
        # Task 4 permits re-reviewing an approved Product while another owner is pending; final closure stops drafting.
        closed = deciding.get(DataUseContract, contract_id)
        assert closed is not None
        closed.status = "approved"
        for required in deciding.scalars(
            select(DataUseContractDataProduct).where(
                DataUseContractDataProduct.data_use_contract_id == contract_id
            )
        ):
            required.approval_status = "approved"
        deciding.commit()
        actor = waiting.get(User, owner_id)
        assert actor is not None
        with pytest.raises(HTTPException) as denied:
            RevisionService(waiting, actor, runtime).draft(contract_id, data)
        assert denied.value.status_code == 403
