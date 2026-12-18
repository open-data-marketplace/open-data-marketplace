"""Browser SSO endpoints; only verified local User objects reach authorization."""

import logging
import secrets

from authlib.integrations.base_client import OAuthError
from fastapi import APIRouter, HTTPException, Request
from httpx2 import HTTPError
from joserfc.errors import JoseError
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from app.core.config import session_cookie_secure
from app.core.dependencies import DatabaseSession
from app.users import oidc_service
from app.users.oidc_settings import AuthSettings, auth_settings
from app.users.router import set_session_cookie

router = APIRouter(prefix="/auth")
logger = logging.getLogger(__name__)


class AuthProviders(BaseModel):
    local: bool
    microsoft: bool
    google: bool = False


@router.get("/providers", response_model=AuthProviders)
def providers() -> AuthProviders:
    # Publish available methods without disclosing tenant details or credentials.
    settings = auth_settings()
    return AuthProviders(
        local=settings.auth_mode != "oidc",
        microsoft=settings.oidc_enabled and settings.identity_provider == "entra",
        google=settings.oidc_enabled and settings.identity_provider == "google",
    )


def require_oidc() -> AuthSettings:
    # Disabled providers cannot start or complete old login attempts.
    settings = auth_settings()
    if not settings.oidc_enabled:
        raise HTTPException(404, "Single sign-on is unavailable")
    return settings


@router.get("/oidc/login", response_class=RedirectResponse, status_code=302)
async def oidc_login(request: Request, db: DatabaseSession) -> RedirectResponse:
    # A fixed configured destination prevents user-controlled redirects after sign-in.
    settings = require_oidc()
    remote = oidc_service.provider(settings)
    request.scope["session"] = {}
    try:
        metadata = await remote.load_server_metadata()
        if metadata.get("issuer") != settings.oidc_issuer_url or not all(
            metadata.get(name)
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri")
        ):
            raise HTTPException(503, "Single sign-on is unavailable")
        response = await remote.authorize_redirect(request, settings.oidc_redirect_uri)
        browser_token = secrets.token_urlsafe(32)
        await run_in_threadpool(
            oidc_service.save_flow, db, browser_token, request.session
        )
    except (OAuthError, HTTPError, ValueError, SQLAlchemyError):
        await run_in_threadpool(db.rollback)
        raise HTTPException(
            503, "Single sign-on is unavailable; please retry"
        ) from None
    response.set_cookie(
        oidc_service.FLOW_COOKIE,
        browser_token,
        max_age=oidc_service.FLOW_SECONDS,
        httponly=True,
        secure=session_cookie_secure(),
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/oidc/callback", response_class=RedirectResponse, status_code=303)
async def oidc_callback(request: Request, db: DatabaseSession) -> RedirectResponse:
    # Consume the attempt before exchanging its code, including on cancellation/failure.
    settings = require_oidc()
    response = RedirectResponse(
        settings.oidc_frontend_url.rstrip("/") + "/?auth_error=sso", status_code=303
    )
    stage = "flow"
    try:
        request.scope["session"] = await run_in_threadpool(
            oidc_service.consume_flow, db, request.cookies.get(oidc_service.FLOW_COOKIE)
        )
        if not request.query_params.get("code") or not request.query_params.get(
            "state"
        ):
            raise HTTPException(400, "Incomplete sign-in")
        remote = oidc_service.provider(settings)
        stage = "token_validation"
        token = await remote.authorize_access_token(
            request,
            claims_options={
                "iss": {
                    "essential": True,
                    "values": (
                        [settings.oidc_issuer_url, "accounts.google.com"]
                        if settings.identity_provider == "google"
                        else [settings.oidc_issuer_url]
                    ),
                }
            },
            leeway=30,
        )
        claims = token.get("userinfo")
        # OAuth profile fields alone are not proof of an authenticated OIDC identity.
        # Authlib replaces userinfo with verified claims only when an ID token exists.
        if not token.get("id_token") or not claims:
            raise HTTPException(400, "Verified identity required")
        stage = "provisioning"
        user = await run_in_threadpool(
            oidc_service.provision_user, db, claims, settings
        )
        # Only a completed sign-in should resume the tab's saved destination.
        stage = "session"
        success = RedirectResponse(
            settings.oidc_frontend_url.rstrip("/") + "/?auth_success=sso",
            status_code=303,
        )
        set_session_cookie(success, user)
        response = success
    except (
        OAuthError,
        JoseError,
        HTTPError,
        ValueError,
        HTTPException,
        SQLAlchemyError,
    ) as error:
        # Provider errors can contain sensitive parameters; never reflect or log them.
        # Controlled categories locate failures without copying provider descriptions or URLs.
        provider_error = (
            error.error
            if isinstance(error, OAuthError)
            and error.error in {"invalid_client", "invalid_grant", "access_denied"}
            else "none"
        )
        logger.warning(
            "event=oidc_callback_failed provider=%s stage=%s category=%s "
            "provider_error=%s flow_cookie_present=%s",
            settings.identity_provider,
            stage,
            type(error).__name__,
            provider_error,
            bool(request.cookies.get(oidc_service.FLOW_COOKIE)),
        )
        await run_in_threadpool(db.rollback)
    response.delete_cookie(
        oidc_service.FLOW_COOKIE,
        httponly=True,
        samesite="lax",
        secure=session_cookie_secure(),
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
