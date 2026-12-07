"""Validated backend-only authentication policy."""

import os
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, model_validator

from app.core.config import session_cookie_secure
from app.core.environment import environment_value


class AuthSettings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    auth_mode: Literal["local", "oidc", "hybrid"] = "local"
    oidc_enabled: bool = False
    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    oidc_redirect_uri: str = ""
    oidc_frontend_url: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_auto_provision: bool = False
    oidc_sync_user_profile: bool = False
    oidc_default_role: Literal["guest"] = "guest"

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        # Only explicitly supported issuers may authenticate Marketplace users.
        if self.auth_mode == "local":
            if self.oidc_enabled:
                raise ValueError("OIDC_ENABLED requires oidc or hybrid AUTH_MODE")
            return self
        if not self.oidc_enabled:
            raise ValueError("OIDC_ENABLED is required for oidc and hybrid modes")
        for name in (
            "oidc_issuer_url",
            "oidc_client_id",
            "oidc_client_secret",
            "oidc_redirect_uri",
            "oidc_frontend_url",
        ):
            value = getattr(self, name)
            if not (
                value.get_secret_value()
                if isinstance(value, SecretStr)
                else value.strip()
            ):
                raise ValueError(f"{name.upper()} is required")
        issuer = urlsplit(self.oidc_issuer_url)
        if self.oidc_issuer_url != "https://accounts.google.com":
            # Entra remains tenant-specific; common/organizations cannot widen access.
            if issuer.scheme != "https" or issuer.netloc != "login.microsoftonline.com":
                raise ValueError(
                    "OIDC_ISSUER_URL must be a trusted Google or Entra issuer"
                )
            parts = issuer.path.strip("/").split("/")
            if len(parts) != 2 or parts[1] != "v2.0" or issuer.query or issuer.fragment:
                raise ValueError("OIDC_ISSUER_URL must use the tenant v2.0 endpoint")
            if str(UUID(parts[0])) != parts[0]:
                raise ValueError("OIDC_ISSUER_URL must contain a canonical tenant UUID")
        callback = urlsplit(self.oidc_redirect_uri)
        frontend = urlsplit(self.oidc_frontend_url)
        for url in (callback, frontend):
            # Parsing a malformed port must fail startup rather than the provider redirect.
            _ = url.port
            if (
                (
                    url.scheme != "https"
                    and not (
                        url.scheme == "http"
                        and url.hostname in {"localhost", "127.0.0.1"}
                    )
                )
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError(
                    "OIDC application URLs require HTTPS or local loopback HTTP"
                )
        if callback.path not in {"/auth/oidc/callback", "/api/auth/oidc/callback"}:
            raise ValueError(
                "OIDC_REDIRECT_URI must target Marketplace's OIDC callback"
            )
        if frontend.path not in {"", "/"} or (frontend.scheme, frontend.hostname) != (
            callback.scheme,
            callback.hostname,
        ):
            raise ValueError("OIDC_FRONTEND_URL must be a same-site root URL")
        if "openid" not in self.oidc_scopes.split():
            raise ValueError("OIDC_SCOPES must include openid")
        return self

    @property
    def identity_provider(self) -> Literal["entra", "google"]:
        # Provider identity comes from trusted configuration, never incoming profile claims.
        return (
            "google"
            if self.oidc_issuer_url == "https://accounts.google.com"
            else "entra"
        )

    @property
    def tenant_id(self) -> str:
        # Google subjects are scoped to its issuer; Entra object IDs are tenant-scoped.
        if self.identity_provider == "google":
            return "accounts.google.com"
        return urlsplit(self.oidc_issuer_url).path.strip("/").split("/")[0]


def auth_settings() -> AuthSettings:
    # Validate production cookie protection before provider parsing, including local password deployments.
    secure = session_cookie_secure()
    # Sanitize startup failures so even malformed credential input cannot leak.
    try:
        settings = AuthSettings.model_validate(
            {
                name: os.environ[name.upper()]
                for name in AuthSettings.model_fields
                if environment_value(name.upper())
            }
        )
        # Public HTTPS deployments must never issue reusable sessions over cleartext.
        if (
            settings.oidc_enabled
            and urlsplit(settings.oidc_redirect_uri).scheme == "https"
            and not secure
        ):
            raise ValueError("HTTPS OIDC requires Secure session cookies")
        return settings
    except (ValidationError, ValueError):
        raise RuntimeError(
            "Invalid authentication configuration; check AUTH_MODE and OIDC settings"
        ) from None
