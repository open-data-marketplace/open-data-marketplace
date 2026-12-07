"""Business Value contracts validate complete benefits and preserve partial edit intent."""

import pytest
from pydantic import ValidationError

from app.business_values.schemas import BusinessValueCreate, BusinessValuePatch

PAYLOAD = {
    "name": "Reduce handling cost",
    "value_type": "QUANTITATIVE",
    "category": "COST_REDUCTION",
    "estimated_value": "1234.50",
    "unit": "EUR",
    "frequency": "RECURRING",
    "recurrence_period": "YEARLY",
    "impact": "HIGH",
    "source": "MANUAL",
}


@pytest.mark.parametrize(
    "changes",
    [
        {"name": " "},
        {"name": "x" * 151},
        {"unit": " "},
        {"unit": "x" * 31},
        {"estimated_value": None},
        {"estimated_value": "-0.01"},
        {"estimated_value": "10000000000000000"},
        {"estimated_value": "0.001"},
        {"estimated_value": "NaN"},
        {"estimated_value": "Infinity"},
        {"value_type": "QUALITATIVE"},
        {"unit": None},
        {"recurrence_period": None},
        {"frequency": "ONE_OFF"},
        {"category": "unknown"},
        {"impact": "high"},
        {"source": "unknown"},
        {"use_case_id": 1},
    ],
)
def test_invalid_complete_benefits(changes: dict[str, object]) -> None:
    # Inconsistent benefits must never reach persistence.
    with pytest.raises(ValidationError):
        BusinessValueCreate.model_validate({**PAYLOAD, **changes})


def test_qualitative_one_off_and_zero_quantitative() -> None:
    # A zero estimate is valid; descriptive benefits and one-off periods remain null.
    assert (
        BusinessValueCreate.model_validate(
            {**PAYLOAD, "estimated_value": 0}
        ).estimated_value
        == 0
    )
    value = BusinessValueCreate.model_validate(
        {
            **PAYLOAD,
            "value_type": "QUALITATIVE",
            "estimated_value": None,
            "unit": None,
            "frequency": "ONE_OFF",
            "recurrence_period": None,
        }
    )
    assert value.estimated_value is None
    assert value.unit is None and value.recurrence_period is None


@pytest.mark.parametrize(
    "field", ["name", "value_type", "category", "frequency", "impact", "source"]
)
def test_patch_cannot_clear_required_metadata(field: str) -> None:
    # Omission is accepted, while null cannot erase a required attribute.
    assert BusinessValuePatch().model_dump(exclude_unset=True) == {}
    with pytest.raises(ValidationError):
        BusinessValuePatch.model_validate({field: None})
    assert BusinessValuePatch(description=None).model_dump(exclude_unset=True) == {
        "description": None
    }
