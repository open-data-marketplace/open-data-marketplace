"""Public bootstrap metadata never contains secrets or authorization internals."""

from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app.core.config import access_settings, registration_enabled
from app.core.dependencies import DatabaseSession
from app.domains.feature_scope import (
    FeatureScopeValues,
    application_scope,
    effective_settings,
)
from app.users.oidc_settings import auth_settings

router = APIRouter()


class PublicConfiguration(BaseModel):
    access_mode: Literal["public", "private"]
    authentication_enabled: bool
    registration_enabled: bool
    experiences: FeatureScopeValues = FeatureScopeValues()


@router.get("/config/public", response_model=PublicConfiguration)
def public_configuration(
    response: Response, db: DatabaseSession
) -> PublicConfiguration:
    # Revalidate every bootstrap; public mode never guesses unavailable backend configuration.
    response.headers["Cache-Control"] = "no-store"
    return PublicConfiguration(
        access_mode=access_settings().access_mode,
        authentication_enabled=True,
        experiences=effective_settings(application_scope(db)),
        registration_enabled=auth_settings().auth_mode != "oidc"
        and registration_enabled(),
    )
