"""DUC persistence checks on an isolated PostgreSQL test database."""

from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import get_args
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import DataUseContractCreate
from app.data_use_contracts.service import (
    approve_data_product,
    create_data_use_contract,
    reject_data_product,
)
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
)
from app.domains.model import Domain
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.duc_catalogue_fixtures import ensure_product_metadata

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass
class World:
    db: Session
    requester: User
    owner: User
    case: UseCase
    products: list[DataProduct]
    contract: DataUseContract


@pytest.fixture
def world(mysql_catalogue) -> Generator[World, None, None]:
    # Each importing module owns its catalogue; commits cannot leak into later publication suites.
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as db,
    ):
        key = uuid4().hex
        requester = User(
            username=f"{key}-requester", password="unused", email="r@example.test"
        )
        owner = User(username=f"{key}-owner", password="unused", email="o@example.test")
        db.add_all([requester, owner])
        db.flush()
        domain = Domain(name=key, description="", functional_owner_id=requester.id)
        db.add(domain)
        db.flush()
        case = UseCase(
            name=key,
            description="",
            business_objective="Improve outcomes",
            type="offensive",
            domain_id=domain.id,
            use_case_owner_id=requester.id,
        )
        products = [
            DataProduct(
                name=f"{key}-{i}",
                definition="Test product",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=domain.id,
                data_product_owner_id=user.id,
                certification_status=False,
            )
            for i, user in enumerate((owner, requester))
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
            purpose="Assess risk",
            justification="Support decisions",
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
        try:
            yield World(db, requester, owner, case, products, contract)
        finally:
            db.close()
            transaction.rollback()


def test_defaults_relationship_loading_and_owner_snapshot(world: World) -> None:
    db, contract = world.db, world.contract
    identifier = contract.id
    db.expire_all()
    loaded = db.get(DataUseContract, identifier)
    assert loaded is not None
    assert loaded is contract
    assert loaded.use_case is world.case
    assert loaded.requested_by is world.requester
    assert loaded.status == "proposed"
    assert loaded.end_date is None
    assert len(loaded.data_products) == 2
    for approval in loaded.data_products:
        assert approval.data_use_contract is loaded
        assert approval in approval.data_product.contract_associations
        assert approval.data_product in world.products
        assert approval.data_product_owner_id == (
            approval.data_product.data_product_owner_id
        )
        assert approval.data_product_owner.id == approval.data_product_owner_id
        assert approval.approval_status == "pending"
        assert approval.approval_comment is None
        assert approval.approved_or_rejected_at is None
    world.products[0].data_product_owner_id = world.requester.id
    db.flush()
    db.expire_all()
    approval = next(
        row for row in contract.data_products if row.data_product is world.products[0]
    )
    assert approval.data_product_owner is world.owner


def test_multiple_contracts_per_use_case_and_products(world: World) -> None:
    second = DataUseContract(
        use_case_activity=world.contract.use_case_activity,
        requested_by=world.requester,
        purpose="Another usage",
        justification="New request",
        start_date=date(2027, 1, 1),
        data_products=[
            DataUseContractDataProduct(
                data_product=world.products[0], data_product_owner=world.owner
            )
        ],
    )
    world.db.add(second)
    world.db.flush()
    world.db.expire_all()
    assert second.use_case is world.contract.use_case
    assert len(world.products[0].contract_associations) == 2
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            DataUseContractDataProduct(
                data_use_contract=second,
                data_product=world.products[0],
                data_product_owner=world.owner,
            )
        )
        world.db.flush()


@pytest.mark.parametrize(
    ("model", "field"),
    [
        (DataUseContract, "use_case_activity_id"),
        (DataUseContract, "requested_by_user_id"),
        (DataUseContractDataProduct, "data_use_contract_id"),
        (DataUseContractDataProduct, "data_product_id"),
        (DataUseContractDataProduct, "data_product_owner_id"),
    ],
)
def test_all_foreign_keys_reject_missing_targets(world: World, model, field) -> None:
    row = (
        world.contract if model is DataUseContract else world.contract.data_products[0]
    )
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.execute(
            update(model).where(model.id == row.id).values({field: 2147483647})
        )


@pytest.mark.parametrize("target", ["case", "product", "requester", "owner"])
def test_referenced_records_cannot_be_deleted(world: World, target: str) -> None:
    row = {
        "case": world.case,
        "product": world.products[0],
        "requester": world.requester,
        "owner": world.owner,
    }[target]
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.execute(delete(type(row)).where(type(row).id == row.id))


@pytest.mark.parametrize("end_date", [None, date(2026, 1, 1), date(2026, 12, 31)])
def test_valid_date_ranges(world: World, end_date: date | None) -> None:
    world.contract.end_date = end_date
    world.db.flush()
    world.db.refresh(world.contract)
    assert world.contract.end_date == end_date


def test_database_rejects_end_date_before_start_date(world: World) -> None:
    with (
        pytest.raises(DBAPIError, match="ck_data_use_contract_date_range"),
        world.db.begin_nested(),
    ):
        world.contract.end_date = date(2025, 12, 31)
        world.db.flush()


@pytest.mark.parametrize("status", get_args(DataUseContractStatus))
def test_approvals_never_automatically_change_contract_status(
    world: World, status: DataUseContractStatus
) -> None:
    world.contract.status = status
    for decision in get_args(DataUseContractApprovalStatus):
        for approval in world.contract.data_products:
            approval.approval_status = decision
            approval.approval_comment = "Explicit decision"
            approval.approved_or_rejected_at = datetime(2026, 2, 1, tzinfo=UTC).replace(
                tzinfo=None
            )
        world.db.flush()
        world.db.expire_all()
        assert world.contract.status == status
        assert all(
            row.approval_status == decision for row in world.contract.data_products
        )


def test_independent_approval_decisions(world: World) -> None:
    first, second = world.contract.data_products
    first.approval_status = "approved"
    first.approval_comment = "Approved for this purpose"
    decision_time = datetime(2026, 2, 1, tzinfo=UTC).replace(tzinfo=None)
    first.approved_or_rejected_at = decision_time
    world.db.flush()
    world.db.expire_all()
    assert first.approval_status == "approved"
    assert first.approved_or_rejected_at == decision_time
    assert second.approval_status == "pending"
    assert second.approval_comment is None
    assert second.approved_or_rejected_at is None


def test_database_defaults_without_orm_and_contract_cascade(world: World) -> None:
    table = DataUseContract.__table__
    result = world.db.connection().execute(
        text(
            "INSERT INTO data_use_contract "
            "(use_case_activity_id, purpose, justification, start_date, requested_by_user_id) "
            "VALUES (:case, 'Test', 'Test', '2026-01-01', :user) RETURNING id"
        ),
        {"case": world.contract.use_case_activity_id, "user": world.requester.id},
    )
    assert isinstance(result, CursorResult)
    identifier = result.scalar_one()
    assert identifier is not None
    assert (
        world.db.scalar(
            text("SELECT status FROM data_use_contract WHERE id=:id"),
            {"id": identifier},
        )
        == "proposed"
    )
    result = world.db.connection().execute(
        text(
            "INSERT INTO data_use_contract_data_product "
            "(data_use_contract_id, data_product_id, data_product_owner_id) "
            "VALUES (:contract, :product, :owner) RETURNING id"
        ),
        {
            "contract": identifier,
            "product": world.products[0].id,
            "owner": world.owner.id,
        },
    )
    assert isinstance(result, CursorResult)
    approval_id = result.scalar_one()
    assert approval_id is not None
    approval = world.db.get(DataUseContractDataProduct, approval_id)
    assert approval is not None
    assert approval.approval_status == "pending"
    world.db.execute(delete(table).where(table.c.id == identifier))
    world.db.expire_all()
    assert world.db.get(DataUseContractDataProduct, approval_id) is None
    assert world.db.get(DataProduct, world.products[0].id) is world.products[0]


@pytest.mark.parametrize(
    ("table", "field"),
    [
        ("data_use_contract", "status"),
        ("data_use_contract_data_product", "approval_status"),
    ],
)
@pytest.mark.parametrize("value", [None, "invalid"])
def test_database_requires_valid_statuses(
    world: World, table: str, field: str, value: str | None
) -> None:
    row = (
        world.contract
        if table == "data_use_contract"
        else world.contract.data_products[0]
    )
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.connection().execute(
            text(f"UPDATE {table} SET {field}=:value WHERE id=:id"),
            {"value": value, "id": row.id},
        )


@pytest.mark.parametrize("model", [DataUseContract, DataUseContractDataProduct])
def test_timestamps_initialize_and_refresh_on_database_updates(
    world: World, model
) -> None:
    row = (
        world.contract if model is DataUseContract else world.contract.data_products[0]
    )
    old = datetime(2020, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    world.db.execute(
        update(model).where(model.id == row.id).values(created_at=old, updated_at=old)
    )
    field = "purpose" if model is DataUseContract else "approval_comment"
    world.db.connection().execute(
        text(f"UPDATE {model.__tablename__} SET {field}='Changed' WHERE id=:id"),
        {"id": row.id},
    )
    world.db.refresh(row)
    assert row.created_at == old
    assert row.updated_at > old


def contract_request(world: World) -> DataUseContractCreate:
    # New submissions require discovered requestable columns; historical manually built contracts retain compatibility.
    ensure_product_metadata(world.db, world.products)
    return DataUseContractCreate(
        use_case_activity_id=world.contract.use_case_activity_id,
        data_product_ids=[product.id for product in world.products],
        purpose="Service-created contract",
        justification="Test complete workflow",
        start_date=date(2026, 1, 1),
    )


def test_service_creation_persists_owner_snapshots(world: World) -> None:
    contract = create_data_use_contract(
        contract_request(world), world.db, world.requester
    )
    identifier = contract.id
    world.db.expire_all()
    saved = world.db.get(DataUseContract, identifier)
    assert saved is not None
    assert saved.status == "proposed"
    assert saved.requested_by is world.requester
    assert saved.use_case is world.case
    assert {
        (row.data_product_id, row.data_product_owner_id, row.approval_status)
        for row in saved.data_products
    } == {
        (product.id, product.data_product_owner_id, "pending")
        for product in world.products
    }


def test_service_decisions_only_change_target_and_contract_and_block_revisions(
    world: World,
) -> None:
    db, contract = world.db, world.contract
    db.commit()
    db.expire_all()
    first, second = contract.data_products
    before_second = (
        second.approval_status,
        second.approval_comment,
        second.approved_or_rejected_at,
        second.updated_at,
    )
    product_updated = world.products[0].updated_at
    before = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    decided = approve_data_product(
        contract.id, first.data_product_id, db, world.owner, "Within purpose"
    )
    assert decided.id == first.id
    db.expire_all()
    assert first.approval_status == "approved"
    assert first.approved_or_rejected_at is not None
    assert first.approved_or_rejected_at >= before
    assert first.approval_comment == "Within purpose"
    assert contract.status == "proposed"
    assert (
        second.approval_status,
        second.approval_comment,
        second.approved_or_rejected_at,
        second.updated_at,
    ) == before_second
    assert world.products[0].updated_at == product_updated
    approve_data_product(contract.id, second.data_product_id, db, world.requester)
    assert contract.status == "approved"
    for decision in (reject_data_product, approve_data_product):
        with pytest.raises(HTTPException) as error:
            decision(contract.id, first.data_product_id, db, world.owner, "Revised")
        assert error.value.status_code == 409
    db.refresh(first)
    db.refresh(contract)
    assert contract.status == "approved"
    assert first.approval_comment == "Within purpose"


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_service_uses_snapshotted_owner_without_admin_override(
    world: World, decision: str
) -> None:
    db, contract = world.db, world.contract
    world.products[0].data_product_owner_id = world.requester.id
    db.commit()
    with pytest.raises(HTTPException) as error:
        approve_data_product(contract.id, world.products[0].id, db, world.requester)
    assert error.value.status_code == 403
    approve_data_product(contract.id, world.products[0].id, db, world.owner)
    world.requester.role = "admin"
    db.commit()
    with pytest.raises(HTTPException) as error:
        if decision == "approved":
            approve_data_product(contract.id, world.products[0].id, db, world.requester)
        else:
            reject_data_product(
                contract.id, world.products[0].id, db, world.requester, "Admin decision"
            )
    assert error.value.status_code == 403
    db.expire_all()
    assert contract.status == "proposed"
    # Approval evidence follows the reviewed Product identity, not relationship loading order.
    approval = next(
        row
        for row in contract.data_products
        if row.data_product_id == world.products[0].id
    )
    assert approval.approval_status == "approved"
    assert approval.approval_comment is None
    assert approval.data_product_owner_id == world.owner.id


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_service_owner_cannot_decide_another_owners_product(
    world: World, decision: str
) -> None:
    db, contract = world.db, world.contract
    db.commit()
    with pytest.raises(HTTPException) as error:
        if decision == "approved":
            approve_data_product(contract.id, world.products[1].id, db, world.owner)
        else:
            reject_data_product(
                contract.id, world.products[1].id, db, world.owner, "Not mine"
            )
    assert error.value.status_code == 403
    db.expire_all()
    assert contract.status == "proposed"
    for approval in contract.data_products:
        assert approval.approval_status == "pending"
        assert approval.approval_comment is None
        assert approval.approved_or_rejected_at is None


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_service_same_owner_decides_multiple_products_independently(
    world: World, decision: str
) -> None:
    db = world.db
    world.products[1].data_product_owner_id = world.owner.id
    db.commit()
    contract = create_data_use_contract(contract_request(world), db, world.requester)
    from app.data_use_contracts.owner_workflow import OwnerWorkflow

    for index, product in enumerate(world.products):
        confirmation = OwnerWorkflow(db, world.owner).scope(contract.id, product.id)
        if decision == "approved":
            approve_data_product(
                contract.id,
                product.id,
                db,
                world.owner,
                expected_revision_id=confirmation.revision_id,
                approved_scope_hash=confirmation.scope_hash,
                idempotency_key=uuid4(),
            )
        else:
            reject_data_product(
                contract.id,
                product.id,
                db,
                world.owner,
                "Not allowed",
                expected_revision_id=confirmation.revision_id,
                idempotency_key=uuid4(),
            )
        db.expire_all()
        if index == 0:
            other = next(
                row
                for row in contract.data_products
                if row.data_product_id == world.products[1].id
            )
            assert other.approval_status == "pending"
            assert other.approved_or_rejected_at is None
    assert contract.status == decision
    assert all(row.approval_status == decision for row in contract.data_products)


def test_service_refreshes_stale_approval_states_before_aggregation(
    world: World,
) -> None:
    db, contract = world.db, world.contract
    first, second = contract.data_products
    db.execute(
        update(DataUseContractDataProduct)
        .where(DataUseContractDataProduct.id == second.id)
        .values(approval_status="approved")
        .execution_options(synchronize_session=False)
    )
    assert second.approval_status == "pending"
    approve_data_product(contract.id, first.data_product_id, db, world.owner)
    assert contract.status == "approved"


def test_relationship_insert_failure_rolls_back_complete_creation(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data_use_contracts import service

    db = world.db
    db.commit()
    before = db.scalar(select(func.count()).select_from(DataUseContract))
    before_approvals = db.scalar(
        select(func.count()).select_from(DataUseContractDataProduct)
    )
    original = service.DataUseContractDataProduct
    count = 0

    def fail_second_relationship(**kwargs: object) -> DataUseContractDataProduct:
        nonlocal count
        count += 1
        if count == 2:
            kwargs["data_product_owner_id"] = 2147483647
        return original(**kwargs)

    monkeypatch.setattr(service, "DataUseContractDataProduct", fail_second_relationship)
    with pytest.raises(HTTPException) as error:
        create_data_use_contract(contract_request(world), db, world.requester)
    assert error.value.status_code == 409
    assert count == 2
    assert db.scalar(select(func.count()).select_from(DataUseContract)) == before
    assert (
        db.scalar(select(func.count()).select_from(DataUseContractDataProduct))
        == before_approvals
    )


def test_decision_commit_failure_rolls_back_approval_and_contract(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, contract = world.db, world.contract
    first, second = contract.data_products
    second.approval_status = "approved"
    db.commit()

    def fail_commit() -> None:
        db.flush()
        raise IntegrityError("commit", {}, ValueError("simulated failure"))

    with monkeypatch.context() as patch:
        patch.setattr(db, "commit", fail_commit)
        with pytest.raises(HTTPException) as error:
            approve_data_product(contract.id, first.data_product_id, db, world.owner)
        assert error.value.status_code == 409
    db.expire_all()
    assert first.approval_status == "pending"
    assert first.approved_or_rejected_at is None
    assert contract.status == "proposed"


def test_implemented_contract_cannot_be_reopened_by_decisions(world: World) -> None:
    world.contract.status = "implemented"
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        reject_data_product(
            world.contract.id, world.products[0].id, world.db, world.owner, "No"
        )
    assert error.value.status_code == 409
    assert world.contract.status == "implemented"
    assert all(row.approval_status == "pending" for row in world.contract.data_products)
