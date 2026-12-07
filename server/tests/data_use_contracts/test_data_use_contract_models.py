import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import get_args

import pytest
from sqlalchemy import CheckConstraint, Date, Text, UniqueConstraint
from sqlalchemy.dialects import postgresql

from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
)
from app.use_cases.model import UseCaseActivity
from app.users.model import User

MODELS = (DataUseContract, DataUseContractDataProduct)


def test_relationships_resolve_during_fresh_application_import() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.main import app",
        ],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("model", MODELS)
def test_contract_models_inherit_maintained_timestamps(model) -> None:
    before = datetime.now(UTC).replace(tzinfo=None)
    instance = model()
    assert before <= instance.created_at == instance.updated_at
    assert list(model.__table__.columns.keys())[-2:] == ["created_at", "updated_at"]


def test_contract_fields_and_date_constraint() -> None:
    table = DataUseContract.__table__
    assert set(table.columns.keys()) == {
        "id",
        "use_case_activity_id",
        "purpose",
        "justification",
        "start_date",
        "end_date",
        "status",
        "requested_by_user_id",
        "requested_by_agent_id",
        "requested_by_agent_name",
        "current_revision_id",
        "effective_revision_id",
        "implemented_revision_id",
        "deletion_pending",
        "unity_view_targets",
        "deployment_state",
        "deployment_attempts",
        "deployment_next_attempt_at",
        "deployment_lease_until",
        "deployment_error",
        "request_risk",
        "created_at",
        "updated_at",
    }
    for name in ("purpose", "justification"):
        assert isinstance(table.c[name].type, Text)
        assert not table.c[name].nullable
    for name in ("start_date", "end_date"):
        assert isinstance(table.c[name].type, Date)
    assert not table.c.start_date.nullable
    assert table.c.end_date.nullable
    assert any(
        isinstance(constraint, CheckConstraint)
        and str(constraint.sqltext) == "end_date IS NULL OR end_date >= start_date"
        for constraint in table.constraints
    )


@pytest.mark.parametrize(
    ("model", "name", "statuses", "default"),
    [
        (DataUseContract, "status", get_args(DataUseContractStatus), "proposed"),
        (
            DataUseContractDataProduct,
            "approval_status",
            get_args(DataUseContractApprovalStatus),
            "pending",
        ),
    ],
)
def test_status_types_defaults_and_invalid_values(
    model, name, statuses, default
) -> None:
    column = model.__table__.c[name]
    assert column.type.enums == list(statuses)
    assert column.type.validate_strings
    assert not column.nullable
    assert column.default.arg == column.server_default.arg == default
    process = column.type.bind_processor(postgresql.dialect())
    assert process is not None
    for status in statuses:
        assert process(status) == status
    with pytest.raises(LookupError):
        process("unknown")


def test_contract_relationships_and_foreign_keys() -> None:
    for model, field, target, ondelete in (
        (DataUseContract, "use_case_activity_id", "use_case_activity.id", "RESTRICT"),
        (DataUseContract, "requested_by_user_id", "users.id", "RESTRICT"),
        (DataUseContract, "requested_by_agent_id", "external_agent.id", "RESTRICT"),
        (
            DataUseContractDataProduct,
            "data_use_contract_id",
            "data_use_contract.id",
            "CASCADE",
        ),
        (DataUseContractDataProduct, "data_product_id", "data_product.id", "RESTRICT"),
        (DataUseContractDataProduct, "data_product_owner_id", "users.id", "RESTRICT"),
    ):
        column = model.__table__.c[field]
        # A contract has one human or agent requester, enforced by the identity check.
        assert column.nullable == (
            model is DataUseContract
            and field in {"requested_by_user_id", "requested_by_agent_id"}
        )
        foreign_key = next(
            fk for fk in column.foreign_keys if fk.target_fullname == target
        )
        assert foreign_key.target_fullname == target
        assert foreign_key.ondelete == ondelete
    assert DataUseContract.use_case_activity.property.mapper.class_ is UseCaseActivity
    assert DataUseContract.requested_by.property.mapper.class_ is User
    assert DataUseContractDataProduct.data_product_owner.property.mapper.class_ is User
    assert DataUseContractDataProduct.data_product.property.mapper.class_ is DataProduct
    assert DataProduct.contract_associations.property.passive_deletes == "all"
    assert "delete" not in DataProduct.contract_associations.property.cascade
    contract = DataUseContract(start_date=date(2026, 1, 1))
    product = DataProduct()
    approval = DataUseContractDataProduct(data_product=product)
    contract.data_products.append(approval)
    assert approval.data_use_contract is contract
    assert product.contract_associations == [approval]


def test_unique_pair_and_lookup_indexes() -> None:
    table = DataUseContractDataProduct.__table__
    assert any(
        isinstance(constraint, UniqueConstraint)
        and tuple(column.name for column in constraint.columns)
        == ("data_use_contract_id", "data_product_id")
        for constraint in table.constraints
    )
    for model, fields in (
        (
            DataUseContract,
            (
                "use_case_activity_id",
                "requested_by_user_id",
                "requested_by_agent_id",
                "status",
                "current_revision_id",
                "effective_revision_id",
                "implemented_revision_id",
            ),
        ),
        (
            DataUseContractDataProduct,
            (
                "data_use_contract_id",
                "data_product_id",
                "data_product_owner_id",
                "approval_status",
                "decision_actor_user_id",
                "decision_revision_id",
            ),
        ),
    ):
        assert {
            tuple(column.name for column in index.columns)
            for index in model.__table__.indexes
        } == {(field,) for field in fields}
