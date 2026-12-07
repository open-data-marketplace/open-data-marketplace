from datetime import UTC, date, datetime
from typing import get_args

import pytest
from pydantic import ValidationError

from app.core.database import model_registry  # noqa: F401
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import (
    DataUseContractAdminApproveRequest,
    DataUseContractApprovalRequest,
    DataUseContractApprovalResponse,
    DataUseContractApproveRequest,
    DataUseContractCreate,
    DataUseContractResponse,
    DataUseContractUpdate,
)
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
)
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User


@pytest.mark.parametrize(
    "model", [DataUseContractApproveRequest, DataUseContractAdminApproveRequest]
)
def test_approval_addendum_requires_policies_and_motivation_together(model) -> None:
    # Administrator accountability is independent of the motivation for scope restrictions.
    base = {"approval_comment": "Administrator approval"}
    for fields in [
        {"policies": {"target": "source_system"}},
        {"policies": {"target": "source_system"}, "addendum_reason": "  "},
        {"addendum_reason": "Minimize sensitive data"},
    ]:
        with pytest.raises(ValidationError):
            model.model_validate({**base, **fields})
    request = model.model_validate(
        {
            **base,
            "policies": {"target": "source_system"},
            "addendum_reason": "Minimize sensitive data",
        }
    )
    assert request.addendum_reason == "Minimize sensitive data"


def test_unchanged_owner_approval_needs_no_administrator_reason() -> None:
    # Owners may approve the original request without a comment; administrators still explain overrides.
    assert DataUseContractApproveRequest().approval_comment is None
    with pytest.raises(ValidationError):
        DataUseContractAdminApproveRequest.model_validate({})


@pytest.fixture
def information() -> dict[str, object]:
    return {
        "purpose": "Assess risk",
        "justification": "Support decisions",
        "start_date": "2026-01-01",
    }


@pytest.fixture
def create_payload(information: dict[str, object]) -> dict[str, object]:
    return {**information, "use_case_activity_id": 21, "data_product_ids": [4, 18]}


def test_create_request_dates_and_normalized_text(
    create_payload: dict[str, object],
) -> None:
    request = DataUseContractCreate.model_validate(
        {**create_payload, "purpose": "  Assess risk \n"}
    )
    assert request.use_case_activity_id == 21
    assert request.data_product_ids == [4, 18]
    assert request.purpose == "Assess risk"
    assert request.start_date == date(2026, 1, 1)
    assert request.end_date is None
    assert request.model_dump(mode="json") == {
        **create_payload,
        "end_date": None,
    }


@pytest.mark.parametrize(
    "field",
    [
        "use_case_activity_id",
        "data_product_ids",
        "purpose",
        "justification",
        "start_date",
    ],
)
def test_create_requires_fields(create_payload: dict[str, object], field: str) -> None:
    create_payload.pop(field)
    with pytest.raises(ValidationError):
        DataUseContractCreate.model_validate(create_payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("use_case_activity_id", None),
        ("use_case_activity_id", 0),
        ("use_case_activity_id", -1),
        ("use_case_activity_id", [12, 13]),
        ("data_product_ids", None),
        ("data_product_ids", []),
        ("data_product_ids", [4, 4]),
        ("data_product_ids", [4, "4"]),
        ("data_product_ids", [0]),
        ("data_product_ids", [-1]),
        ("data_product_ids", [None]),
        ("purpose", None),
        ("purpose", ""),
        ("purpose", " \t\n"),
        ("justification", None),
        ("justification", ""),
        ("justification", " \t\n"),
        ("start_date", None),
        ("start_date", "not-a-date"),
        ("end_date", "not-a-date"),
        ("end_date", "2025-12-31"),
    ],
)
def test_create_rejects_invalid_fields(
    create_payload: dict[str, object], field: str, value: object
) -> None:
    with pytest.raises(ValidationError):
        DataUseContractCreate.model_validate({**create_payload, field: value})


@pytest.mark.parametrize("model", [DataUseContractCreate, DataUseContractUpdate])
@pytest.mark.parametrize("end_date", [None, "2026-01-01", "2026-12-31"])
def test_requests_accept_valid_date_ranges(
    model, information: dict[str, object], end_date: str | None
) -> None:
    payload = {**information, "end_date": end_date}
    if model is DataUseContractCreate:
        payload.update(use_case_activity_id=21, data_product_ids=[4])
    request = model.model_validate(payload)
    assert request.end_date == (
        date.fromisoformat(end_date) if end_date is not None else None
    )


@pytest.mark.parametrize("model", [DataUseContractCreate, DataUseContractUpdate])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "approved"),
        ("approval_status", "approved"),
        ("requested_by_user_id", 1),
        ("data_product_owner_id", 1),
        ("approved_or_rejected_at", "2026-01-01T00:00:00"),
        ("data_products", [{"approval_status": "approved"}]),
        ("created_at", "2026-01-01T00:00:00"),
        ("unexpected", "value"),
    ],
)
def test_contract_requests_forbid_server_managed_fields(
    model, information: dict[str, object], field: str, value: object
) -> None:
    payload = {**information, field: value}
    if model is DataUseContractCreate:
        payload.update(use_case_activity_id=21, data_product_ids=[4])
    with pytest.raises(ValidationError) as error:
        model.model_validate(payload)
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_update_replaces_information_and_defaults_end_date_to_none(
    information: dict[str, object],
) -> None:
    request = DataUseContractUpdate.model_validate(information)
    assert request.model_dump() == {
        **information,
        "start_date": date(2026, 1, 1),
        "end_date": None,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("purpose", " \n"),
        ("justification", "\t"),
        ("start_date", None),
        ("end_date", "2025-12-31"),
        ("use_case_activity_id", 12),
        ("data_product_ids", [4]),
    ],
)
def test_update_rejects_invalid_information_and_membership_changes(
    information: dict[str, object], field: str, value: object
) -> None:
    with pytest.raises(ValidationError):
        DataUseContractUpdate.model_validate({**information, field: value})


@pytest.mark.parametrize("field", ["purpose", "justification", "start_date"])
def test_update_requires_complete_information(
    information: dict[str, object], field: str
) -> None:
    information.pop(field)
    with pytest.raises(ValidationError):
        DataUseContractUpdate.model_validate(information)


@pytest.mark.parametrize("decision", ["approved", "rejected"])
@pytest.mark.parametrize("comment", [None, "Owner decision"])
def test_approval_request_accepts_only_explicit_decisions(
    decision: str, comment: str | None
) -> None:
    if decision == "rejected" and comment is None:
        with pytest.raises(ValidationError, match="rejection comment"):
            DataUseContractApprovalRequest.model_validate(
                {"approval_status": decision, "approval_comment": comment}
            )
        return
    request = DataUseContractApprovalRequest.model_validate(
        {"approval_status": decision, "approval_comment": comment}
    )
    assert request.approval_status == decision
    assert request.approval_comment == comment


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"approval_status": "pending"},
        {"approval_status": "implemented"},
        {"approval_status": "unknown"},
        {"approval_status": None},
        {"approval_status": "rejected"},
        {"approval_status": "rejected", "approval_comment": " \t\n"},
        {"approval_status": "approved", "data_product_owner_id": 1},
        {"approval_status": "approved", "status": "approved"},
        {"approval_status": "approved", "approved_or_rejected_at": None},
    ],
)
def test_approval_request_rejects_invalid_or_server_managed_fields(payload) -> None:
    with pytest.raises(ValidationError):
        DataUseContractApprovalRequest.model_validate(payload)


def test_approval_comment_is_optional() -> None:
    assert (
        DataUseContractApprovalRequest(approval_status="approved").approval_comment
        is None
    )


@pytest.mark.parametrize("comment", ["", " \t\n"])
def test_admin_approval_requires_nonblank_reason(comment: str) -> None:
    with pytest.raises(ValidationError):
        DataUseContractAdminApproveRequest(approval_comment=comment)


@pytest.mark.parametrize("status", get_args(DataUseContractApprovalStatus))
def test_approval_response_supports_all_persisted_states(status) -> None:
    response = DataUseContractApprovalResponse(
        approval_status=status,
        approval_comment=None,
        approved_or_rejected_at=None,
        decision_actor_user_id=None,
        decision_actor=None,
        is_admin_override=False,
    )
    assert response.approval_status == status


@pytest.mark.parametrize("status", get_args(DataUseContractStatus))
def test_response_loads_nested_orm_records_without_passwords(status) -> None:
    timestamp = datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    requester = User(
        id=1,
        username="requester",
        firstname="Requesting",
        lastname="User",
        email="requester@example.test",
        password="not-for-response",
        role="guest",
    )
    owner = User(
        id=2,
        username="owner",
        firstname="Product",
        lastname="Owner",
        email="owner@example.test",
        password="not-for-response",
        role="guest",
    )
    case = UseCase(
        id=12,
        name="Risk analysis",
        description="Analyze risk",
        business_objective="Assess exposure",
        type="defensive",
        use_case_owner_id=requester.id,
        domain_id=3,
        status="active",
        created_at=timestamp,
        updated_at=timestamp,
    )
    product = DataProduct(
        ownership_acknowledged=False,
        id=4,
        family_id=4,
        name="Risk metrics",
        definition="Risk measurements",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=owner.id,
        domain_id=3,
        certification_status=False,
        icon="database",
        status="published",
        last_updated=timestamp,
    )
    approval = DataUseContractDataProduct(
        id=7,
        data_use_contract_id=9,
        data_product_id=product.id,
        data_product=product,
        data_product_owner_id=owner.id,
        data_product_owner=owner,
        approval_status="approved",
        approval_comment="Approved for risk analysis",
        approved_or_rejected_at=timestamp,
        is_admin_override=False,
        created_at=timestamp,
        updated_at=timestamp,
    )
    contract = DataUseContract(
        id=9,
        status=status,
        use_case_activity_id=21,
        use_case_activity=UseCaseActivity(
            use_case=case,
            name="Test activity",
            description="Use data in this scenario",
            id=21,
            use_case_id=case.id,
        ),
        purpose="Analyze risk",
        justification="Support decisions",
        start_date=date(2026, 1, 1),
        end_date=None,
        requested_by_user_id=requester.id,
        requested_by=requester,
        data_products=[approval],
        # The persisted contract receives the default attempt count on creation.
        deployment_attempts=0,
        created_at=timestamp,
        updated_at=timestamp,
    )
    response = DataUseContractResponse.model_validate(contract)
    output = response.model_dump(mode="json")
    assert output["id"] == 9
    assert output["status"] == status
    assert output["use_case"]["id"] == 12
    assert output["use_case"]["name"] == "Risk analysis"
    assert output["purpose"] == contract.purpose
    assert output["justification"] == contract.justification
    assert output["start_date"] == "2026-01-01"
    assert output["end_date"] is None
    assert output["requested_by"]["username"] == "requester"
    assert output["data_products"][0]["data_product"]["name"] == "Risk metrics"
    assert output["data_products"][0]["data_product_owner"]["username"] == "owner"
    assert output["data_products"][0]["approval_status"] == "approved"
    assert output["data_products"][0]["approval_comment"] == approval.approval_comment
    assert response.data_products[0].approved_or_rejected_at == timestamp
    assert response.created_at == response.updated_at == timestamp
    assert response.data_products[0].created_at == timestamp
    assert response.data_products[0].updated_at == timestamp
    assert "password" not in response.model_dump_json()
    assert (
        DataUseContractResponse.model_validate_json(response.model_dump_json())
        == response
    )


def test_json_schema_exposes_validation_and_separates_write_contracts() -> None:
    create = DataUseContractCreate.model_json_schema()
    assert create["additionalProperties"] is False
    assert create["properties"]["use_case_activity_id"]["exclusiveMinimum"] == 0
    assert create["properties"]["data_product_ids"]["minItems"] == 1
    assert create["properties"]["data_product_ids"]["items"]["exclusiveMinimum"] == 0
    assert create["properties"]["start_date"]["format"] == "date"
    assert "status" not in create["properties"]
    update = DataUseContractUpdate.model_json_schema()
    assert set(update["properties"]) == {
        "purpose",
        "justification",
        "start_date",
        "end_date",
    }
    decision = DataUseContractApprovalRequest.model_json_schema()
    assert decision["properties"]["approval_status"]["enum"] == ["approved", "rejected"]
