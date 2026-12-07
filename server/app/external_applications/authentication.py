"""Only explicitly selected application operations accept application credentials."""

from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException

from app.authorization.authentication import resolve_principal
from app.authorization.principal import ApplicationPrincipal, PublicationPrincipal
from app.core.dependencies import SESSION_COOKIE, DatabaseSession
from app.external_agents import service as credentials
from app.external_applications import service


def get_publication_principal(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> PublicationPrincipal:
    # An explicit bearer never falls back to a human session; other REST/MCP resolvers remain agent-only.
    if authorization is not None:
        record = credentials.authenticate_credential(db, authorization)
        if record.application is not None:
            return service.authenticate_token(db, authorization)
    return resolve_principal(db, session_token, authorization)


CurrentPublicationPrincipal = Annotated[
    PublicationPrincipal, Depends(get_publication_principal)
]


def get_application_publication_principal(
    actor: CurrentPublicationPrincipal,
) -> ApplicationPrincipal:
    # Application endpoints never inherit an administrator's browser identity or an Agent's grants.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(
            403, "Use an enabled external application token for this API"
        )
    return actor


CurrentApplicationPublicationPrincipal = Annotated[
    ApplicationPrincipal, Depends(get_application_publication_principal)
]


def get_application_principal(
    db: DatabaseSession,
    authorization: Annotated[str | None, Header()] = None,
) -> ApplicationPrincipal:
    # Application operations require an explicit bearer and never fall back to browser cookies.
    if authorization is None:
        raise HTTPException(401, "Use an external application bearer token")
    return service.authenticate_application(db, authorization)


CurrentApplicationPrincipal = Annotated[
    ApplicationPrincipal, Depends(get_application_principal)
]
