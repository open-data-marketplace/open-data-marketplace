"""Real two-session owner races retain immutable evidence in a dedicated PostgreSQL database."""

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
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
    effective_access,
)
from app.data_use_contracts.owner_workflow import (
    ConsumerAmendmentRequest,
    OwnerAddendumRequest,
    OwnerWorkflow,
    fingerprint,
)
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.schemas import DataUseContractCreate
from app.data_use_contracts.service import create_data_use_contract
from app.domains.model import Domain
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.duc_catalogue_fixtures import populate_products

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_duc_owner_concurrency_test")
    or os.environ.get("RUN_DUC_OWNER_CONCURRENCY_TEST") != "1",
    reason="requires dedicated _duc_owner_concurrency_test and RUN_DUC_OWNER_CONCURRENCY_TEST=1",
)


@pytest.mark.parametrize("mode", ["addendums", "approvals", "identical_retry"])
def test_concurrent_owner_mutations(mode: str) -> None:
    # Committed history is deliberately retained; ordinary rollback fixtures cannot model separate writers.
    runtime = get_revision_runtime()
    with Session(engine, expire_on_commit=False, autoflush=False) as db:
        key = uuid4().hex
        requester = User(username=f"requester-{key}", password="unused", email="")
        owners = [
            User(username=f"owner-{index}-{key}", password="unused", email="")
            for index in range(2)
        ]
        db.add_all([requester, *owners])
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=requester.id)
        db.add(domain)
        db.flush()
        case = UseCase(
            name=key,
            description="",
            business_objective="Race protection",
            type="offensive",
            use_case_owner_id=requester.id,
            domain_id=domain.id,
        )
        products = [
            DataProduct(
                name=f"product-{index}-{key}",
                definition="",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=owner.id,
                domain_id=domain.id,
                certification_status=False,
            )
            for index, owner in enumerate(owners)
        ]
        db.add_all([case, *products])
        db.flush()
        populate_products(db, products)
        activity = UseCaseActivity(
            use_case=case, name="Test activity", description="Use data in this scenario"
        )
        db.add(activity)
        db.flush()
        contract = create_data_use_contract(
            DataUseContractCreate(
                use_case_activity_id=activity.id,
                data_product_ids=[product.id for product in products],
                purpose="Concurrent owners",
                justification="Protect independent approvals",
                start_date=date(2026, 1, 1),
            ),
            db,
            requester,
        )
        assert contract.current_revision_id is not None
        root = db.get(DataUseContractRevision, contract.current_revision_id)
        assert root is not None
        initial = snapshot(root)
        contract_id, root_id = contract.id, root.id
        requester_id = requester.id
        owner_ids, product_ids = (
            [owner.id for owner in owners],
            [product.id for product in products],
        )
        requests = []
        for index in range(2):
            policies = initial.policies.model_copy(deep=True)
            next(
                column
                for column in policies.columns
                if column.data_product_id == product_ids[index]
            ).action = "exclude"
            requests.append(
                OwnerAddendumRequest(
                    expected_revision_id=root_id,
                    idempotency_key=uuid4(),
                    policies=policies,
                    reason="Owner minimization",
                )
            )
    barrier = Barrier(2)

    def worker(index: int) -> tuple[int, int]:
        # Each thread owns its Session and enters with the same optimistic revision expectation.
        actual = 0 if mode == "identical_retry" else index
        with Session(engine, expire_on_commit=False, autoflush=False) as db:
            actor = db.get(User, owner_ids[actual])
            assert actor is not None
            flow = OwnerWorkflow(db, actor, runtime)
            barrier.wait(timeout=20)
            try:
                if mode == "approvals":
                    decision = flow.decision(
                        contract_id,
                        product_ids[actual],
                        expected_revision_id=root_id,
                        expected_scope_hash=fingerprint(initial, product_ids[actual]),
                        key=requests[actual].idempotency_key,
                        decision="approved",
                        reason="Reviewed",
                    )
                    assert decision.decision_revision_id is not None
                    return 200, decision.decision_revision_id
                row = flow.addendum(contract_id, product_ids[actual], requests[actual])
                return 201, row.id
            except HTTPException as error:
                return error.status_code, 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, range(2)))
    if mode == "identical_retry":
        assert results[0] == results[1] and results[0][0] == 201
    else:
        assert sorted(status for status, _ in results) == (
            [200, 409] if mode == "approvals" else [201, 409]
        )
        loser = next(
            index for index, (status, _) in enumerate(results) if status == 409
        )
        with Session(engine, expire_on_commit=False, autoflush=False) as db:
            actor = db.get(User, owner_ids[loser])
            assert actor is not None
            flow = OwnerWorkflow(db, actor, runtime)
            current = flow.pointer(contract_id, False, True)
            if mode == "approvals":
                flow.decision(
                    contract_id,
                    product_ids[loser],
                    expected_revision_id=current.id,
                    expected_scope_hash=fingerprint(initial, product_ids[loser]),
                    key=uuid4(),
                    decision="approved",
                    reason="Refreshed review",
                )
            else:
                assert current.policies is not None
                next(
                    column
                    for column in current.policies.columns
                    if column.data_product_id == product_ids[loser]
                ).action = "exclude"
                flow.addendum(
                    contract_id,
                    product_ids[loser],
                    OwnerAddendumRequest(
                        expected_revision_id=current.id,
                        idempotency_key=uuid4(),
                        policies=current.policies,
                        reason="Rebased independent owner scope",
                    ),
                )
    with Session(engine) as db:
        revisions = list(
            db.scalars(
                select(DataUseContractRevision)
                .where(DataUseContractRevision.data_use_contract_id == contract_id)
                .order_by(DataUseContractRevision.revision_number)
            )
        )
        assert [row.revision_number for row in revisions] == (
            [1, 2] if mode == "identical_retry" else [1, 2, 3]
        )
        contract = db.get(DataUseContract, contract_id)
        assert contract is not None
        if mode == "approvals":
            assert (
                contract.effective_revision_id == revisions[-1].id
                and contract.status == "approved"
            )
        elif mode == "addendums":
            assert (
                len(
                    [
                        column
                        for column in snapshot(revisions[-1]).policies.columns
                        if column.action == "exclude"
                    ]
                )
                == 2
            )

    if mode == "approvals":
        verify_amendment_read_boundary(
            contract_id, requester_id, product_ids[1], owner_ids[1]
        )


def verify_amendment_read_boundary(
    contract_id: int, requester_id: int, product_id: int, owner_id: int
) -> None:
    # A Session opened before another approved amendment must preserve the newer effective pointer.
    runtime = get_revision_runtime()
    with (
        Session(engine, expire_on_commit=False, autoflush=False) as waiting,
        Session(engine, expire_on_commit=False, autoflush=False) as fresh,
    ):
        requester = waiting.get(User, requester_id)
        old = waiting.get(DataUseContract, contract_id)
        assert requester is not None and old is not None
        old_effective = old.effective_revision_id
        current_requester = fresh.get(User, requester_id)
        owner = fresh.get(User, owner_id)
        contract = fresh.get(DataUseContract, contract_id)
        assert (
            current_requester is not None and owner is not None and contract is not None
        )
        contract.implemented_revision_id = old_effective
        fresh.commit()
        consumer = OwnerWorkflow(fresh, current_requester, runtime)

        def request() -> ConsumerAmendmentRequest:
            # Consumer changes start from the actual effective snapshot and retain its portable extension.
            current = consumer.pointer(contract_id, False, True)
            proposal = consumer._proposal(consumer.revision(contract_id, current.id))
            next(
                column
                for column in proposal.policies.columns
                if column.data_product_id == product_id and column.action == "include"
            ).action = "exclude"
            portable = ContractScope.model_validate(
                custom_value(proposal.odcs_document, SCOPE_PROPERTY)
            )
            portable.policies = proposal.policies
            portable.effective_access = effective_access(proposal.policies)
            entries = proposal.odcs_document["customProperties"]
            assert isinstance(entries, list)
            for entry in entries:
                if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
                    entry["value"] = portable.model_dump(mode="json")
            return ConsumerAmendmentRequest.model_validate(
                {
                    **proposal.model_dump(mode="json"),
                    "idempotency_key": str(uuid4()),
                    "change_summary": "Consumer narrows Product scope",
                }
            )

        first = consumer.amendment(contract_id, request())
        owner_flow = OwnerWorkflow(fresh, owner, runtime)
        confirmation = owner_flow.scope(contract_id, product_id)
        owner_flow.decision(
            contract_id,
            product_id,
            expected_revision_id=first.id,
            expected_scope_hash=confirmation.scope_hash,
            key=uuid4(),
            decision="approved",
            reason="Reviewed amendment",
        )
        effective = contract.effective_revision_id
        assert effective is not None and effective != old_effective
        second = request()
        result = OwnerWorkflow(waiting, requester, runtime).amendment(
            contract_id, second
        )
        refreshed = waiting.get(DataUseContract, contract_id)
        assert refreshed is not None
        assert refreshed.effective_revision_id == effective
        assert refreshed.implemented_revision_id == old_effective
        assert (
            result.parent_revision_id == effective
            and result.revision_type == "requested"
        )
