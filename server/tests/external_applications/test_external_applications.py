"""Application inputs expose publication configuration without writable agent authority."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationRead,
    ExternalApplicationTokenCreate,
    ExternalApplicationTokenRead,
)


@pytest.mark.parametrize(
    "changes",
    [
        {"domain_id": None},
        {"domain_id": 0},
        {"name": " "},
        {"description": " "},
        {"client_type": "external_agent"},
        {"permissions": ["data_management_search"]},
        {"domain_role": "lead_data_steward"},
        {"application_id": 1},
    ],
)
def test_application_registration_forbids_missing_domain_and_extra_authority(changes):
    # Authority comes from a human administrator and the server-owned publication boundary, never body-supplied grants.
    with pytest.raises(ValidationError):
        ExternalApplicationConfiguration.model_validate(
            {
                "name": "Pipeline",
                "description": "Publish data products",
                "domain_id": 1,
                **changes,
            }
        )


@pytest.mark.parametrize(
    "expiry", ["2099-01-01T00:00:00", datetime.now(UTC) - timedelta(seconds=1)]
)
def test_application_expiry_requires_aware_future_time(expiry):
    # Application tokens retain the same explicit UTC-aware lifetime validation as agent credentials.
    with pytest.raises(ValidationError):
        ExternalApplicationTokenCreate.model_validate({"expires_at": expiry})


def test_normal_application_responses_have_no_secret_or_digest():
    # Registration and credential inventories cannot disclose reusable credential material.
    assert (
        not {"token", "token_hash", "permissions", "domain_role"}
        & ExternalApplicationRead.model_fields.keys()
    )
    assert (
        not {"token", "token_hash"} & ExternalApplicationTokenRead.model_fields.keys()
    )
    assert ExternalApplicationTokenCreate(expires_at=None).expires_at is None
