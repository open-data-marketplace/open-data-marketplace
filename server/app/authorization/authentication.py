"""Shared caller resolution keeps human sessions and agent credentials distinct."""

from typing import Annotated

from fastapi import Cookie, Depends, Header
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.core.dependencies import SESSION_COOKIE, DatabaseSession, get_current_user
from app.external_agents.service import authenticate_token


def resolve_principal(
    db: Session, cookie: str | None, authorization: str | None
) -> Principal:
    # An explicit agent credential cannot fall back to a browser's more privileged session.
    if authorization is not None:
        return authenticate_token(db, authorization)
    return get_current_user(db, cookie)


def get_current_principal(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    # Endpoints that deliberately support both caller kinds share MCP's credential precedence.
    return resolve_principal(db, session_token, authorization)


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
