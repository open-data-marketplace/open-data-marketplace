from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request

from app.authorization import policy
from app.core.database.session import SessionLocal
from app.core.dependencies import SESSION_COOKIE, CurrentUser, get_current_user
from app.users.model import User

from .contracts import RetrievalService
from .errors import RetrievalError
from .repository import MarketplaceRepository
from .schemas import RetrievalContext
from .service import HybridRetrievalService
from .settings import RetrievalSettings, retrieval_settings


def configured_settings() -> RetrievalSettings:
    try:
        return retrieval_settings()
    except RetrievalError as error:
        raise HTTPException(
            status_code=503, detail={"code": error.code.value}
        ) from error


def context_for_user(user: User, settings: RetrievalSettings) -> RetrievalContext:
    # Governance responsibilities grant edits, not a fabricated read-domain restriction.
    return RetrievalContext(
        principal_id=user.id,
        session_version=user.session_version,
        is_administrator=policy.is_admin(user),
        include_drafts=settings.include_drafts_by_default,
        include_archived=settings.include_archived_by_default,
    )


def authenticated_context(user: CurrentUser) -> RetrievalContext:
    return context_for_user(user, configured_settings())


def authenticated_read_context(
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> RetrievalContext:
    # Independent reads need only an identity snapshot, not an authentication checkout during their work.
    with SessionLocal() as db:
        user = get_current_user(db, session_token, authorization)
        return context_for_user(user, configured_settings())


def authenticated_streaming_context(
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> RetrievalContext:
    # Finish authentication in one short transaction before any provider or stream work.
    with SessionLocal() as db:
        user = get_current_user(db, session_token)
        return context_for_user(user, configured_settings())


def get_retrieval_service(request: Request) -> RetrievalService:
    settings = configured_settings()
    return HybridRetrievalService(
        settings,
        MarketplaceRepository(SessionLocal, settings),
        getattr(request.app.state, "embedding_service", None),
        getattr(request.app.state, "semantic_vector_store", None),
    )


RetrievalServiceDependency = Annotated[RetrievalService, Depends(get_retrieval_service)]
RetrievalContextDependency = Annotated[RetrievalContext, Depends(authenticated_context)]
IndependentContextDependency = Annotated[
    RetrievalContext, Depends(authenticated_read_context)
]
StreamingContextDependency = Annotated[
    RetrievalContext, Depends(authenticated_streaming_context)
]
