from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.core.database.session import get_db
from app.core.security import read_session_claims
from app.users.model import User

DatabaseSession = Annotated[Session, Depends(get_db)]
SESSION_COOKIE = "marketplace_session"


def get_current_user(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    # Disabled accounts and revoked sessions cannot browse through any human entry point.
    if authorization is not None:
        raise HTTPException(401, "Use a browser session for this operation")
    claims = read_session_claims(session_token) if session_token else None
    user = db.get(User, claims.user_id) if claims is not None else None
    if (
        user is None
        or user.is_disabled
        or claims is None
        or user.session_version != claims.session_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    set_audit_actor(db, user)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def get_optional_user(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    # Only the absence of credentials is anonymous; invalid credentials never gain fallback access.
    if authorization is not None:
        raise HTTPException(401, "Use a browser session for catalogue discovery")
    if session_token is None:
        return None
    return get_current_user(db, session_token)


OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def get_catalogue_reader(user: OptionalUser) -> User | None:
    # Private deployments retain a sign-in gate even for the public-safe catalogue projection.
    from app.core.config import access_settings

    if user is None and access_settings().access_mode == "private":
        raise HTTPException(401, "Not authenticated")
    return user


CatalogueReader = Annotated[User | None, Depends(get_catalogue_reader)]
