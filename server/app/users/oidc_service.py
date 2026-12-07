"""Trusted provider adapters and provisioning behind Authlib's OIDC validation."""

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from authlib.integrations.starlette_client import OAuth, StarletteOAuth2App
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.core.config import encryption_key
from app.core.security import hash_password
from app.users.model import User
from app.users.oidc_model import OidcFlow
from app.users.oidc_settings import AuthSettings

FLOW_COOKIE = "marketplace_oidc_flow"
FLOW_SECONDS = 600


def provider(settings: AuthSettings) -> StarletteOAuth2App:
    # Authlib owns discovery, authorization-code exchange, PKCE and ID token verification.
    oauth = OAuth()
    return oauth.register(
        settings.identity_provider,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret.get_secret_value(),
        server_metadata_url=settings.oidc_issuer_url.rstrip("/")
        + "/.well-known/openid-configuration",
        client_kwargs={
            "scope": settings.oidc_scopes,
            "code_challenge_method": "S256",
            "token_endpoint_auth_method": "client_secret_post",
            "timeout": 15,
        },
    )


def save_flow(db: Session, browser_token: str, data: dict) -> None:
    # Expired attempts are disposable; no provider tokens enter this store.
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(delete(OidcFlow).where(OidcFlow.expires_at <= now))
    db.merge(
        OidcFlow(
            token_hash=hashlib.sha256(browser_token.encode()).hexdigest(),
            payload=Fernet(encryption_key().get_secret_value())
            .encrypt(json.dumps(data).encode())
            .decode(),
            expires_at=now + timedelta(seconds=FLOW_SECONDS),
        )
    )
    db.commit()


def consume_flow(db: Session, browser_token: str | None) -> dict:
    # Row locking and deletion make a browser-bound authorization attempt single use.
    if not browser_token or len(browser_token) > 128:
        raise HTTPException(400, "Sign-in expired; please try again")
    row = db.scalar(
        select(OidcFlow)
        .where(
            OidcFlow.token_hash == hashlib.sha256(browser_token.encode()).hexdigest()
        )
        .with_for_update()
    )
    if row is None:
        db.rollback()
        raise HTTPException(400, "Sign-in expired; please try again")
    payload, expires_at = row.payload, row.expires_at
    db.delete(row)
    db.commit()
    if expires_at <= datetime.now(UTC).replace(tzinfo=None):
        raise HTTPException(400, "Sign-in expired; please try again")
    try:
        return json.loads(
            Fernet(encryption_key().get_secret_value()).decrypt(payload.encode())
        )
    except (InvalidToken, ValueError):
        raise HTTPException(400, "Sign-in expired; please try again") from None


def identity_claims(claims: dict, settings: AuthSettings) -> tuple[str, str]:
    # Google's immutable subject identifies an account independently of email or Workspace.
    if settings.identity_provider == "google":
        subject = claims.get("sub")
        if (
            not isinstance(subject, str)
            or not 0 < len(subject) <= 255
            or not subject.isascii()
            or any(character.isspace() for character in subject)
        ):
            raise HTTPException(403, "Identity is not permitted")
        return settings.tenant_id, subject
    # Entra oid is tenant-scoped; email and the application-specific sub are not account keys.
    try:
        tenant = str(UUID(claims.get("tid", "")))
        subject = str(UUID(claims.get("oid", "")))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(403, "Identity is not permitted") from None
    if tenant != settings.tenant_id:
        raise HTTPException(403, "Identity is not permitted")
    return tenant, subject


def profile_value(claims: dict, name: str) -> str | None:
    # Missing optional attributes never erase Marketplace profile information.
    value = claims.get(name)
    return (
        value.strip()
        if isinstance(value, str) and 0 < len(value.strip()) <= 255
        else None
    )


def profile_email(claims: dict, *, identity_provider: str = "entra") -> str | None:
    # Google email is accepted only when verified; neither provider's email links accounts.
    if identity_provider == "google" and claims.get("email_verified") is not True:
        return None
    names = (
        ("email",) if identity_provider == "google" else ("email", "preferred_username")
    )
    for name in names:
        value = profile_value(claims, name)
        if value and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            return value
    return None


def provision_user(db: Session, claims: dict, settings: AuthSettings) -> User:
    # Retry bounded uniqueness races after rollback to observe the winning account.
    tenant, subject = identity_claims(claims, settings)
    email = profile_email(claims, identity_provider=settings.identity_provider)
    identity = (
        User.identity_provider == settings.identity_provider,
        User.external_tenant_id == tenant,
        User.external_subject_id == subject,
    )
    for attempt in range(4):
        user = db.scalar(select(User).where(*identity))
        creating = user is None
        if user is None:
            if not settings.oidc_auto_provision:
                raise HTTPException(403, "This identity has no Marketplace account")
            if not email:
                raise HTTPException(
                    403, "A valid email profile is required to create an account"
                )
            prefix = email.split("@", 1)[0][:180]
            username = prefix
            if (
                attempt
                or db.scalar(select(User.id).where(User.username == username))
                is not None
            ):
                suffix = hashlib.sha256(
                    f"{tenant}:{subject}:{attempt}".encode()
                ).hexdigest()[:24]
                username = f"{prefix}-{suffix}"
            user = User(
                username=username,
                email=email,
                password=hash_password(secrets.token_urlsafe(48)),
                role=settings.oidc_default_role,
                identity_provider=settings.identity_provider,
                external_tenant_id=tenant,
                external_subject_id=subject,
            )
            db.add(user)
        if user.is_disabled:
            db.rollback()
            raise HTTPException(403, "Marketplace account is disabled")
        if creating or settings.oidc_sync_user_profile:
            if email:
                user.email = email
            for source, target in (
                ("given_name", "firstname"),
                ("family_name", "lastname"),
                ("name", "display_name"),
            ):
                value = profile_value(claims, source)
                if value:
                    setattr(user, target, value)
        # Provisioning changes belong to the authenticated SSO identity, never its tokens.
        set_audit_actor(db, user)
        user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
        try:
            db.commit()
            db.refresh(user)
            return user
        except IntegrityError:
            db.rollback()
    raise HTTPException(409, "Account creation conflicted; please try signing in again")
