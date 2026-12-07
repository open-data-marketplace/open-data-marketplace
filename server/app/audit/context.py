"""Trusted audit context: who actually performed a governed change, and how.

The context is built only from verified authority (an authenticated principal, or an
identity explicitly assigned by trusted internal code) and is bound to the database
session that will perform the writes. Request bodies never supply actor identity.
A ContextVar is deliberately not the source of identity: it could leak between tasks,
whereas the session binding follows the transaction that carries the writes.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Literal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.audit.metrics import record_metric
from app.audit.request_scope import note_verified_actor
from app.audit.vocabulary import AUDIT_SOURCES, AuditSource
from app.authorization.principal import (
    AgentPrincipal,
    ApplicationPrincipal,
    PublicationPrincipal,
)

AuditActorKind = Literal[
    "user", "agent", "application", "assistant", "system", "anonymous"
]
# Label for a caller who never proved an identity; it is not stored as an actor ID.
ANONYMOUS_LABEL = "unauthenticated"

_CONTEXT_KEY = "audit_context"
# Legacy key kept so code that reads the session's principal keeps working.
_ACTOR_KEY = "audit_actor"
_OPERATION_TX_KEY = "audit_context_transaction"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")

ASSISTANT_IDENTITY = "marketplace-assistant"
# System identities are a closed list: trusted internal code must pick one explicitly,
# and a missing human identity can never be papered over with an invented system actor.
SYSTEM_IDENTITIES = frozenset(
    {
        "source-system-scanner",
        "scheduled-task",
        "background-worker",
        "internal-maintenance",
        "issue-automation",
        "seed-loader",
    }
)


class AuditContextError(RuntimeError):
    """The audit context is invalid, ambiguous or cannot be rebound safely."""


class MissingAuditContextError(AuditContextError):
    """A governed write was attempted without a trusted actor; the write is refused."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        record_metric("missing_context")


@dataclass(frozen=True)
class AuditContext:
    """Immutable attribution for every audit event written through one session."""

    actor_kind: AuditActorKind
    actor_id: str
    source: AuditSource
    user_id: int | None = None
    agent_id: int | None = None
    application_id: int | None = None
    # Verified human initiator of an assistant-driven change.
    on_behalf_of_user_id: int | None = None
    # Credential record identifier only; token material never reaches the context.
    credential_id: str | None = None
    scopes: tuple[str, ...] = ()
    request_id: str | None = None
    correlation_id: str | None = None
    operation_id: str = field(default_factory=lambda: str(uuid4()))
    # Conversation, run or tool references that link an assistant action to its origin.
    references: tuple[tuple[str, str], ...] = ()
    principal: PublicationPrincipal | None = None

    def __post_init__(self) -> None:
        if self.source not in AUDIT_SOURCES:
            raise AuditContextError(f"Unsupported audit source: {self.source!r}")
        for label, value in (
            ("actor ID", self.actor_id),
            ("request ID", self.request_id),
            ("correlation ID", self.correlation_id),
            ("operation ID", self.operation_id),
            ("credential ID", self.credential_id),
        ):
            if value is not None and not _IDENTIFIER.match(value):
                raise AuditContextError(f"Invalid audit context {label}")
        kind = self.actor_kind
        identifiers = {
            "user": self.user_id,
            "agent": self.agent_id,
            "application": self.application_id,
        }
        if kind in identifiers:
            # Exactly the actor's own identifier may be present, and it must match.
            if identifiers[kind] is None or self.actor_id != str(identifiers[kind]):
                raise AuditContextError(f"A {kind} context needs its own identifier")
            if sum(value is not None for value in identifiers.values()) != 1:
                raise AuditContextError("A context identifies exactly one actor")
            if self.on_behalf_of_user_id is not None:
                raise AuditContextError(f"A {kind} cannot act on behalf of a user")
        elif kind == "assistant":
            if self.actor_id != ASSISTANT_IDENTITY:
                raise AuditContextError("Unknown assistant identity")
            if self.on_behalf_of_user_id is None or self.on_behalf_of_user_id < 1:
                raise AuditContextError(
                    "Assistant changes must name the authenticated initiating user"
                )
            if any(value is not None for value in identifiers.values()):
                raise AuditContextError("An assistant is not a user, agent or app")
        elif kind == "system":
            if self.actor_id not in SYSTEM_IDENTITIES:
                raise AuditContextError("Unknown system identity")
            if self.on_behalf_of_user_id is not None or any(
                value is not None for value in identifiers.values()
            ):
                raise AuditContextError("A system actor carries no personal identity")
        elif kind == "anonymous":
            if self.actor_id != ANONYMOUS_LABEL or any(
                value is not None
                for value in (*identifiers.values(), self.on_behalf_of_user_id)
            ):
                raise AuditContextError("An anonymous caller carries no identity")
        else:
            raise AuditContextError(f"Unsupported actor kind: {kind!r}")

    def with_request(
        self, request_id: str | None = None, correlation_id: str | None = None
    ) -> "AuditContext":
        """Attach request correlation without changing who the actor is."""
        return replace(
            self,
            request_id=request_id or self.request_id,
            correlation_id=correlation_id or self.correlation_id,
        )

    @classmethod
    def for_principal(
        cls,
        principal: PublicationPrincipal,
        *,
        request_id: str | None = None,
        correlation_id: str | None = None,
    ) -> "AuditContext":
        """Attribute to the authenticated caller, never to whoever issued its token."""
        if isinstance(principal, AgentPrincipal):
            return cls(
                "agent",
                str(principal.agent_id),
                "mcp",
                agent_id=principal.agent_id,
                credential_id=str(principal.credential_id),
                scopes=tuple(sorted(principal.permissions)),
                request_id=request_id,
                correlation_id=correlation_id,
                principal=principal,
            )
        if isinstance(principal, ApplicationPrincipal):
            return cls(
                "application",
                str(principal.application_id),
                "api",
                application_id=principal.application_id,
                credential_id=str(principal.credential_id),
                scopes=tuple(sorted(principal.permissions)),
                request_id=request_id,
                correlation_id=correlation_id,
                principal=principal,
            )
        return cls(
            "user",
            str(principal.id),
            "api",
            user_id=principal.id,
            request_id=request_id,
            correlation_id=correlation_id,
            principal=principal,
        )

    @classmethod
    def for_assistant(
        cls,
        initiator_user_id: int,
        *,
        conversation_id: str | None = None,
        run_id: str | None = None,
        tool_call_id: str | None = None,
        request_id: str | None = None,
    ) -> "AuditContext":
        """The assistant acts for an authenticated person, who stays attributable."""
        references = tuple(
            (name, value)
            for name, value in (
                ("conversation_id", conversation_id),
                ("run_id", run_id),
                ("tool_call_id", tool_call_id),
            )
            if value is not None
        )
        return cls(
            "assistant",
            ASSISTANT_IDENTITY,
            "assistant",
            on_behalf_of_user_id=initiator_user_id,
            request_id=request_id,
            correlation_id=run_id,
            references=references,
        )

    @classmethod
    def for_anonymous(
        cls, *, source: AuditSource = "api", request_id: str | None = None
    ) -> "AuditContext":
        """A caller that failed to prove who they are; usable for security events only."""
        return cls("anonymous", ANONYMOUS_LABEL, source, request_id=request_id)

    @classmethod
    def for_user_id(
        cls, user_id: int, *, source: AuditSource = "api"
    ) -> "AuditContext":
        """A person already authenticated by the caller, for sessions opened outside a request dependency."""
        return cls("user", str(user_id), source, user_id=user_id)

    @classmethod
    def for_system(
        cls, identity: str, *, source: AuditSource = "worker"
    ) -> "AuditContext":
        """Only internal code may assign a system identity, and only a registered one."""
        return cls("system", identity, source)


def bind_audit_context(db: Session, context: AuditContext) -> None:
    """Bind trusted attribution to the session that will perform the writes.

    Rebinding to a different actor is refused while the session holds pending writes, so a reused session cannot attribute one
    actor's change to another.
    """
    if context.actor_kind == "anonymous":
        raise AuditContextError(
            "An unauthenticated caller cannot perform audited writes"
        )
    current = db.info.get(_CONTEXT_KEY)
    if not isinstance(current, AuditContext):
        current = None
    if current is not None and not _same_actor(current, context):
        if db.new or db.dirty or db.deleted:
            raise AuditContextError(
                "The audit actor cannot change while writes are pending"
            )
    # The operation ID groups one logical operation; rebinding the same actor keeps it.
    if current is not None and _same_actor(current, context):
        context = replace(context, operation_id=current.operation_id)
    db.info[_CONTEXT_KEY] = context
    # A later denial in the same request can then name the verified caller.
    note_verified_actor(context)
    if context.principal is not None:
        db.info[_ACTOR_KEY] = context.principal
    else:
        db.info.pop(_ACTOR_KEY, None)


def _same_actor(first: AuditContext, second: AuditContext) -> bool:
    return (
        first.actor_kind,
        first.actor_id,
        first.on_behalf_of_user_id,
        first.credential_id,
        first.source,
    ) == (
        second.actor_kind,
        second.actor_id,
        second.on_behalf_of_user_id,
        second.credential_id,
        second.source,
    )


def mark_audited_write(db: Session) -> None:
    """Remember that the open transaction already carries events for this actor."""
    db.info[_OPERATION_TX_KEY] = True


def clear_audited_writes(db: Session) -> None:
    db.info.pop(_OPERATION_TX_KEY, None)


def current_audit_context(db: Session) -> AuditContext | None:
    """Return the trusted context bound to the session, if any."""
    context = db.info.get(_CONTEXT_KEY)
    if isinstance(context, AuditContext):
        return context
    # A person registering themselves only gains an identifier when the row is flushed.
    principal = db.info.get(_ACTOR_KEY)
    if principal is not None and getattr(principal, "id", None) is not None:
        resolved = AuditContext.for_principal(principal)
        db.info[_CONTEXT_KEY] = resolved
        return resolved
    return None


def has_deferred_actor(db: Session) -> bool:
    """True when a verified principal is bound but is still awaiting its identifier."""
    principal = db.info.get(_ACTOR_KEY)
    return principal is not None and getattr(principal, "id", None) is None


def clear_audit_context(db: Session) -> None:
    """Remove attribution when a session is handed to another task."""
    db.info.pop(_CONTEXT_KEY, None)
    db.info.pop(_ACTOR_KEY, None)
    clear_audited_writes(db)


@contextmanager
def audit_context(db: Session, context: AuditContext) -> Iterator[AuditContext]:
    """Bind attribution for a block and restore the previous binding afterwards."""
    previous = db.info.get(_CONTEXT_KEY)
    previous_actor = db.info.get(_ACTOR_KEY)
    bind_audit_context(db, context)
    try:
        yield db.info[_CONTEXT_KEY]
    finally:
        # Restoring directly is safe: the block's writes were audited under its context.
        if previous is None:
            clear_audit_context(db)
        else:
            db.info[_CONTEXT_KEY] = previous
            if previous_actor is None:
                db.info.pop(_ACTOR_KEY, None)
            else:
                db.info[_ACTOR_KEY] = previous_actor
