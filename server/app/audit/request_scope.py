"""Per-request facts shared between authentication, handlers and security auditing.

Held in a ContextVar holding one mutable object, because synchronous dependencies run
in a threadpool and only mutations of a shared object are visible to the request.
It records identifiers only and never decides who may write: trusted write context
still lives on the database session.
"""

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.audit.context import AuditContext


@dataclass
class RequestScope:
    """Per-request facts the security recorder may use; identifiers only, no content."""

    request_id: str | None = None
    # Set once the caller proved who they are, so a later denial names them.
    verified: "AuditContext | None" = None
    # A specific recorder already described this refusal; the generic handler skips it.
    recorded: bool = False


_scope: ContextVar[RequestScope | None] = ContextVar(
    "audit_request_scope", default=None
)


def begin_request(request_id: str | None) -> Token["RequestScope | None"]:
    """Open a mutable scope shared with threadpool dependencies of this request."""
    return _scope.set(RequestScope(request_id=request_id))


def end_request(token: Token["RequestScope | None"]) -> None:
    # Context never outlives the request, so one request cannot inherit another's actor.
    _scope.reset(token)


def current_scope() -> RequestScope | None:
    return _scope.get()


def note_verified_actor(context: "AuditContext") -> None:
    """Remember the verified caller so a later authorization denial can name them."""
    scope = _scope.get()
    if scope is not None and context.actor_kind != "anonymous":
        scope.verified = context
