from datetime import date
from itertools import product
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401
from app.data_products.model import DataProduct
from app.data_use_contracts import service as contract_service
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import DataUseContractCreate
from app.data_use_contracts.service import (
    admin_approve_data_product,
    approve_data_product,
    calculate_contract_status,
    create_data_use_contract,
    delete_data_use_contract,
    reject_data_product,
)
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User


@pytest.fixture(autouse=True)
def enabled_contributions(monkeypatch):
    # This fake store isolates contract roles, snapshots and failures; real PostgreSQL tests cover contribution scopes.
    monkeypatch.setattr(
        contract_service, "require_contribution", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        contract_service, "require_resource_contribution", lambda *args, **kwargs: None
    )


@pytest.mark.parametrize("role", ["guest", "central_data_steward"])
def test_delete_requires_administrator_before_database_access(role: str) -> None:
    db = MagicMock(spec=Session)
    with pytest.raises(HTTPException) as error:
        delete_data_use_contract(5, db, User(id=1, role=role))
    assert error.value.status_code == 403
    db.scalar.assert_not_called()
    db.execute.assert_not_called()


def test_delete_requires_enabled_administrator() -> None:
    db = MagicMock(spec=Session)
    with pytest.raises(HTTPException) as error:
        delete_data_use_contract(5, db, User(id=1, role="admin", is_disabled=True))
    assert error.value.status_code == 403
    db.scalar.assert_not_called()


def test_delete_releases_pointers_and_removes_newest_revisions_first() -> None:
    db = MagicMock(spec=Session)
    contract = DataUseContract(
        id=5,
        current_revision_id=12,
        effective_revision_id=11,
        implemented_revision_id=11,
    )
    db.scalar.return_value = contract
    db.scalars.return_value = [12, 11]
    delete_data_use_contract(5, db, User(id=1, role="admin"))
    assert contract.deletion_pending is True
    assert contract.current_revision_id is None
    assert contract.effective_revision_id is None
    assert contract.implemented_revision_id is None
    statements = [call.args[0] for call in db.execute.call_args_list]
    assert [statement.table.name for statement in statements] == [
        "data_use_contract_data_product",
        "data_use_contract_revision",
        "data_use_contract_revision",
        "data_use_contract",
    ]
    assert [statements[i].compile().params["id_1"] for i in (1, 2)] == [12, 11]
    db.commit.assert_called_once()
    db.rollback.assert_not_called()


def test_delete_missing_contract_returns_not_found() -> None:
    db = MagicMock(spec=Session)
    # The deployment lock succeeds before the lookup reports the missing contract.
    db.scalar.side_effect = [True, None]
    with pytest.raises(HTTPException) as error:
        delete_data_use_contract(5, db, User(id=1, role="admin"))
    assert error.value.status_code == 404
    db.execute.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        IntegrityError("delete", {}, Exception()),
        OperationalError("delete", {}, Exception()),
    ],
)
def test_delete_rolls_back_storage_failures(failure: Exception) -> None:
    db = MagicMock(spec=Session)
    db.scalar.return_value = DataUseContract(id=5)
    db.scalars.return_value = []
    db.execute.side_effect = failure
    with pytest.raises(
        HTTPException if isinstance(failure, IntegrityError) else OperationalError
    ) as error:
        delete_data_use_contract(5, db, User(id=1, role="admin"))
    if isinstance(error.value, HTTPException):
        assert error.value.status_code == 409
    db.rollback.assert_called_once()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["approved", "pending", "approved"], "proposed"),
        (["approved", "approved", "approved"], "approved"),
        (["approved", "rejected", "pending"], "rejected"),
        (["pending"], "proposed"),
        (["approved"], "approved"),
        (["rejected"], "rejected"),
        (["pending", "pending"], "proposed"),
    ],
)
def test_requested_status_combinations(statuses, expected) -> None:
    assert calculate_contract_status(statuses) == expected


def test_all_approval_combinations_and_orderings() -> None:
    for count in (1, 2, 3, 4):
        for statuses in product(("pending", "approved", "rejected"), repeat=count):
            expected = (
                "rejected"
                if "rejected" in statuses
                else "approved"
                if set(statuses) == {"approved"}
                else "proposed"
            )
            assert calculate_contract_status(statuses) == expected
            assert calculate_contract_status(statuses) != "implemented"


def test_empty_contract_is_not_vacuously_approved() -> None:
    with pytest.raises(ValueError, match="at least one"):
        calculate_contract_status([])


@pytest.fixture
def data() -> DataUseContractCreate:
    return DataUseContractCreate(
        use_case_activity_id=21,
        data_product_ids=[4, 18],
        purpose="Assess risk",
        justification="Support decisions",
        start_date=date(2026, 1, 1),
    )


@pytest.fixture
def db() -> MagicMock:
    session = MagicMock(spec=Session)
    session.scalar.return_value = UseCaseActivity(
        id=21, use_case_id=12, use_case=UseCase(id=12, domain_id=1)
    )
    session.scalars.return_value = [
        DataProduct(id=4, data_product_owner_id=2),
        DataProduct(id=18, data_product_owner_id=3),
    ]
    return session


def test_creation_snapshots_owners_and_commits_once(data, db) -> None:
    contract = create_data_use_contract(data, db, User(id=1))
    assert contract.status == "proposed"
    assert contract.requested_by_user_id == 1
    assert contract.use_case_id == 12
    assert [
        (row.data_product_id, row.data_product_owner_id)
        for row in contract.data_products
    ] == [(4, 2), (18, 3)]
    assert all(row.approval_status == "pending" for row in contract.data_products)
    db.add.assert_called_once_with(contract)
    db.commit.assert_called_once()


@pytest.mark.parametrize("identifiers", [[], [4, 4]])
def test_service_rejects_invalid_membership_even_if_schema_is_bypassed(
    data, db, identifiers
) -> None:
    data.data_product_ids = identifiers
    with pytest.raises(HTTPException) as error:
        create_data_use_contract(data, db, User(id=1))
    assert error.value.status_code == 422
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("missing", ["case", "product"])
def test_missing_references_fail_before_writes(data, db, missing) -> None:
    if missing == "case":
        db.scalar.return_value = None
    else:
        db.scalars.return_value = [DataProduct(id=4, data_product_owner_id=2)]
    with pytest.raises(HTTPException) as error:
        create_data_use_contract(data, db, User(id=1))
    assert error.value.status_code == 422
    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


@pytest.mark.parametrize("operation", ["create", "approve", "reject"])
@pytest.mark.parametrize("failure", ["integrity", "operational"])
def test_database_failures_roll_back_atomically(data, db, operation, failure) -> None:
    contract = DataUseContract(id=9, status="proposed")
    approval = DataUseContractDataProduct(
        data_product_id=4, data_product_owner_id=1, approval_status="pending"
    )
    if operation != "create":
        db.scalar.return_value = contract
        db.scalars.return_value = [approval]
    exception = (
        IntegrityError("insert", {}, ValueError("private database details"))
        if failure == "integrity"
        else OperationalError("update", {}, ValueError("connection lost"))
    )
    db.commit.side_effect = exception
    with pytest.raises(
        HTTPException if failure == "integrity" else OperationalError
    ) as error:
        if operation == "create":
            create_data_use_contract(data, db, User(id=1))
        elif operation == "approve":
            approve_data_product(9, 4, db, User(id=1))
        else:
            reject_data_product(9, 4, db, User(id=1), "Not allowed")
    if failure == "integrity":
        assert isinstance(error.value, HTTPException)
        assert error.value.status_code == 409
        assert "private database details" not in str(error.value)
    db.rollback.assert_called_once()


@pytest.mark.parametrize("comment", ["", " \t\n", None])
def test_rejection_requires_comment_before_any_query(db, comment) -> None:
    with pytest.raises(HTTPException) as error:
        reject_data_product(9, 4, db, User(id=1), comment)
    assert error.value.status_code == 422
    db.scalar.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("missing_contract", 404),
        ("missing_product", 404),
        ("wrong_owner", 403),
        ("implemented", 409),
    ],
)
def test_invalid_decisions_leave_state_unchanged(db, condition, expected) -> None:
    contract = DataUseContract(
        id=9, status="implemented" if condition == "implemented" else "proposed"
    )
    approval = DataUseContractDataProduct(
        data_product_id=4, data_product_owner_id=1, approval_status="pending"
    )
    db.scalar.return_value = None if condition == "missing_contract" else contract
    db.scalars.return_value = [] if condition == "missing_product" else [approval]
    actor = User(id=2 if condition == "wrong_owner" else 1, role="guest")
    with pytest.raises(HTTPException) as error:
        approve_data_product(9, 4, db, actor)
    assert error.value.status_code == expected
    assert approval.approval_status == "pending"
    assert approval.approved_or_rejected_at is None
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


def test_decision_locks_contract_and_refreshes_all_approvals(db) -> None:
    contract = DataUseContract(id=9, status="proposed")
    approval = DataUseContractDataProduct(
        data_product_id=4,
        data_product_owner_id=1,
        approval_status="pending",
    )
    db.scalar.return_value = contract
    db.scalars.return_value = [approval]
    result = approve_data_product(9, 4, db, User(id=1))
    assert result is approval
    assert contract.status == "approved"
    assert approval.approval_comment is None
    assert approval.decision_actor_user_id == 1
    assert approval.is_admin_override is False
    assert approval.approved_or_rejected_at is not None
    for query in (db.scalar.call_args.args[0], db.scalars.call_args.args[0]):
        assert "FOR UPDATE" in str(query.compile(dialect=postgresql.dialect()))
        assert query.get_execution_options()["populate_existing"] is True
    db.commit.assert_called_once()


def test_admin_can_override_pending_approval_without_replacing_owner(db) -> None:
    contract = DataUseContract(id=9, status="proposed")
    target = DataUseContractDataProduct(
        data_product_id=4, data_product_owner_id=2, approval_status="pending"
    )
    rejected = DataUseContractDataProduct(
        data_product_id=18, data_product_owner_id=3, approval_status="rejected"
    )
    db.scalar.return_value = contract
    db.scalars.return_value = [target, rejected]

    saved = admin_approve_data_product(
        9, 4, db, User(id=2, role="admin"), "Governance reviewed the request"
    )

    assert saved is target
    assert target.approval_status == "approved"
    assert target.data_product_owner_id == 2
    assert target.decision_actor_user_id == 2
    assert target.is_admin_override is True
    assert target.approval_comment == "Governance reviewed the request"
    assert target.approved_or_rejected_at is not None
    assert contract.status == "rejected"
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    ("actor", "reason", "status"),
    [
        (User(id=7, role="guest"), "Reviewed", 403),
        (User(id=7, role="admin"), "  ", 422),
    ],
)
def test_admin_override_requires_admin_role_and_nonblank_reason(
    db, actor, reason, status
) -> None:
    with pytest.raises(HTTPException) as error:
        admin_approve_data_product(9, 4, db, actor, reason)
    assert error.value.status_code == status
    db.scalar.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("decision", ["approved", "rejected"])
@pytest.mark.parametrize(
    ("actor_id", "role", "allowed"),
    [
        (2, "guest", True),
        (2, "admin", True),
        (1, "guest", False),
        (1, "admin", False),
        (3, "steward", False),
        (3, "admin", False),
        (99, "guest", False),
    ],
)
def test_only_association_owner_can_decide(
    db, decision, actor_id, role, allowed
) -> None:
    contract = DataUseContract(id=9, requested_by_user_id=1, status="proposed")
    target = DataUseContractDataProduct(
        data_product_id=4, data_product_owner_id=2, approval_status="pending"
    )
    other = DataUseContractDataProduct(
        data_product_id=18, data_product_owner_id=3, approval_status="pending"
    )
    db.scalar.return_value = contract
    db.scalars.return_value = [target, other]
    actor = User(id=actor_id, role=role)

    def decide() -> DataUseContractDataProduct:
        if decision == "approved":
            return approve_data_product(9, 4, db, actor, "Owner decision")
        return reject_data_product(9, 4, db, actor, "Owner decision")

    if allowed:
        assert decide() is target
        assert target.approval_status == decision
        assert target.approved_or_rejected_at is not None
        db.commit.assert_called_once()
    else:
        with pytest.raises(HTTPException) as error:
            decide()
        assert error.value.status_code == 403
        assert target.approval_status == "pending"
        assert target.approval_comment is None
        assert target.approved_or_rejected_at is None
        assert contract.status == "proposed"
        db.commit.assert_not_called()
        db.rollback.assert_called_once()
    assert other.approval_status == "pending"
    assert other.approval_comment is None
    assert other.approved_or_rejected_at is None


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_owner_can_decide_each_of_their_products_individually(db, decision) -> None:
    contract = DataUseContract(id=9, requested_by_user_id=1, status="proposed")
    approvals = [
        DataUseContractDataProduct(
            data_product_id=identifier,
            data_product_owner_id=2,
            approval_status="pending",
        )
        for identifier in (4, 18)
    ]
    db.scalar.return_value = contract
    db.scalars.return_value = approvals
    owner = User(id=2)
    for index, approval in enumerate(approvals):
        if decision == "approved":
            approve_data_product(9, approval.data_product_id, db, owner)
        else:
            reject_data_product(9, approval.data_product_id, db, owner, "Not allowed")
        assert approval.approval_status == decision
        if index == 0:
            assert approvals[1].approval_status == "pending"
    assert contract.status == decision
    assert db.commit.call_count == 2


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_owner_cannot_decide_on_implemented_contract(db, decision) -> None:
    contract = DataUseContract(id=9, status="implemented")
    approval = DataUseContractDataProduct(
        data_product_id=4, data_product_owner_id=2, approval_status="pending"
    )
    db.scalar.return_value = contract
    db.scalars.return_value = [approval]
    with pytest.raises(HTTPException) as error:
        if decision == "approved":
            approve_data_product(9, 4, db, User(id=2))
        else:
            reject_data_product(9, 4, db, User(id=2), "Not allowed")
    assert error.value.status_code == 409
    assert contract.status == "implemented"
    assert approval.approval_status == "pending"
    assert approval.approved_or_rejected_at is None
    db.commit.assert_not_called()
