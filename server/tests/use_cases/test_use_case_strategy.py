"""Strategic criticality stays manual and validates full and partial assessments."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.authorization.principal import AgentPrincipal
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCasePatch, UseCaseWrite
from app.use_cases.strategic_schemas import StrategicAssessmentResponse, StrategicFields
from app.use_cases.strategy import apply_strategy
from app.users.model import User

CORE = dict(
    name="Reporting",
    description="Regulated reporting",
    business_objective="Meet obligations",
    type="defensive",
    domain_id=1,
    use_case_owner_id=1,
)


@pytest.mark.parametrize("importance", ["critical", "high"])
@pytest.mark.parametrize("text", [None, "", " \t\n"])
def test_required_justification(importance, text):
    # High criticality is valid without a monetary benefit, but always needs a reason.
    with pytest.raises(ValidationError, match="justification"):
        UseCaseWrite.model_validate(
            CORE | {"strategic_importance": importance, "strategic_justification": text}
        )


@pytest.mark.parametrize("importance", [None, "medium", "low"])
def test_optional_justification_and_backwards_compatibility(importance):
    # Unassessed historical records remain NULL, never silently Medium.
    data = UseCaseWrite.model_validate(CORE | {"strategic_importance": importance})
    assert data.strategic_justification is None
    assert UseCaseWrite.model_validate(CORE).strategic_importance is None


@pytest.mark.parametrize(
    "payload",
    [
        {"strategic_importance": "urgent"},
        {"strategic_drivers": ["arbitrary"]},
        {"strategic_drivers": ["risk_management", "risk_management"]},
        {"strategic_assessed_by_user_id": 5},
        {"strategic_assessed_at": "2026-01-01T00:00:00Z"},
        {"strategic_assessed_by": {"id": 5}},
    ],
)
def test_controlled_values_and_server_owned_identity(payload):
    # Both existing writes and PATCH reject fabricated classifications or caller-supplied attribution.
    for schema in (UseCaseWrite, UseCasePatch):
        with pytest.raises(ValidationError):
            schema.model_validate((CORE if schema is UseCaseWrite else {}) | payload)


def test_partial_updates_validate_existing_assessment():
    # Omitting importance cannot remove the justification needed by the current stored importance.
    case = UseCase(
        **CORE,
        strategic_importance="high",
        strategic_justification="Essential reporting",
    )
    db = MagicMock()
    with pytest.raises(HTTPException) as failure:
        apply_strategy(db, case, UseCasePatch(strategic_justification="  "), User(id=1))
    assert failure.value.status_code == 422
    assert case.strategic_justification == "Essential reporting"
    assert case.strategic_assessed_at is None


def test_unchanged_assessment_does_not_change_attribution():
    # Text normalization and driver display order do not create fictional reassessments.
    case = UseCase(
        **CORE,
        strategic_importance="low",
        strategic_justification="Small improvement",
        strategic_assessed_at=datetime(2026, 1, 1),
    )
    assert not apply_strategy(
        MagicMock(),
        case,
        UseCasePatch(strategic_justification=" Small improvement "),
        User(id=1),
    )
    assert case.strategic_assessed_at == datetime(2026, 1, 1)
    assessed_at = StrategicAssessmentResponse.model_validate(case).strategic_assessed_at
    assert assessed_at is not None and assessed_at.isoformat().endswith("+00:00")


def test_agent_cannot_assess_as_a_human():
    # Agent credentials never inherit a human assessor, including their credential issuer.
    actor = MagicMock(spec=AgentPrincipal)
    with pytest.raises(HTTPException) as failure:
        apply_strategy(
            MagicMock(),
            UseCase(**CORE),
            StrategicFields.model_validate({"strategic_importance": "low"}),
            actor,
        )
    assert failure.value.status_code == 403
