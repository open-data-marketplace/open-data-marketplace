"""Short-lived transactions protect ownership and fence overlapping agent runs."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal
from app.users.model import User

from .model import AgentConversation, AgentMessage
from .schemas import ChatConversation, ChatRequest, ChatSource, ChatTurn
from .settings import AgentSettings


def now() -> datetime:
    # MySQL stores application timestamps in UTC without timezone offsets.
    return datetime.now(UTC).replace(tzinfo=None)


def owned(
    db: Session, conversation_id: str, principal: int, lock: bool = False
) -> AgentConversation:
    # Unknown and foreign conversations deliberately have the same response.
    query = select(AgentConversation).where(
        AgentConversation.id == conversation_id, AgentConversation.owner_id == principal
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Conversation not found")
    return row


def message_view(row: AgentMessage) -> ChatTurn:
    # Expired work is interrupted even after a process restart.
    status = row.status
    if status == "running" and row.expires_at < now():
        status = "cancelled"
    return ChatTurn(
        id=row.id,
        request_id=row.request_id,
        prompt=row.prompt,
        answer=row.answer if status in {"completed", "partial"} else "",
        status=status,
        sources=[
            ChatSource.model_validate({"evidence_contract_version": None, **item})
            for item in row.sources
        ]
        if status in {"completed", "partial"}
        else [],
        evidence_refs=(row.evidence_refs or [])
        if status in {"completed", "partial"}
        else [],
        degraded=row.degraded,
        created_at=row.created_at,
    )


def view(db: Session, row: AgentConversation, include_turns: bool) -> ChatConversation:
    # Restore only a bounded recent window; titles remain available in the sidebar.
    turns = (
        list(
            db.scalars(
                select(AgentMessage)
                .where(AgentMessage.conversation_id == row.id)
                .order_by(AgentMessage.position.desc())
                .limit(100)
            )
        )
        if include_turns
        else []
    )
    return ChatConversation(
        id=row.id,
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
        turns=[message_view(item) for item in reversed(turns)],
    )


def create(principal: int) -> ChatConversation:
    # Creating a conversation needs no provider request or model credentials.
    with SessionLocal() as db, db.begin():
        # Retain the human initiator while omitting all conversation content.
        actor = db.get(User, principal)
        if actor is not None:
            set_audit_actor(db, actor)
        row = AgentConversation(
            id=str(uuid4()), owner_id=principal, title="New conversation"
        )
        db.add(row)
        db.flush()
        return view(db, row, False)


def listing(principal: int) -> list[ChatConversation]:
    # Never load another user's titles or message content.
    with SessionLocal() as db:
        rows = db.scalars(
            select(AgentConversation)
            .where(AgentConversation.owner_id == principal)
            .order_by(AgentConversation.updated_at.desc())
            .limit(100)
        )
        return [view(db, row, False) for row in rows]


def read(conversation_id: str, principal: int) -> ChatConversation:
    # Source visibility is rechecked by the orchestration service before delivery.
    with SessionLocal() as db:
        return view(db, owned(db, conversation_id, principal), True)


def remove(conversation_id: str, principal: int) -> None:
    # Delete only the owner's conversation; the database cascades all stored turns.
    with SessionLocal() as db, db.begin():
        # Retain the human initiator while omitting all conversation content.
        actor = db.get(User, principal)
        if actor is not None:
            set_audit_actor(db, actor)
        conversation = owned(db, conversation_id, principal, True)
        db.delete(conversation)


def remove_all(principal: int) -> None:
    # Clear the owner's entire history atomically, including chats beyond the listing limit.
    with SessionLocal() as db, db.begin():
        # Retain the human initiator while omitting all conversation content.
        actor = db.get(User, principal)
        if actor is not None:
            set_audit_actor(db, actor)
        db.execute(
            delete(AgentConversation).where(AgentConversation.owner_id == principal)
        )


def begin(
    conversation_id: str, principal: int, request: ChatRequest, settings: AgentSettings
) -> ChatTurn:
    # The conversation lock makes duplicate submission and concurrent turns atomic.
    with SessionLocal() as db, db.begin():
        # Retain the human initiator while omitting all conversation content.
        actor = db.get(User, principal)
        if actor is not None:
            set_audit_actor(db, actor)
        conversation = owned(db, conversation_id, principal, True)
        if len(request.message) > settings.max_message_characters:
            raise HTTPException(422, "Question exceeds the configured limit")
        existing = db.scalar(
            select(AgentMessage).where(
                AgentMessage.conversation_id == conversation_id,
                AgentMessage.request_id == str(request.request_id),
            )
        )
        if existing is not None:
            raise HTTPException(
                409, "This question was already submitted; restore the conversation"
            )
        running = list(
            db.scalars(
                select(AgentMessage).where(
                    AgentMessage.conversation_id == conversation_id,
                    AgentMessage.status == "running",
                )
            )
        )
        for row in running:
            if row.expires_at >= now():
                raise HTTPException(
                    409, "A response is already running in this conversation"
                )
            row.status = "cancelled"
        row = AgentMessage(
            id=str(uuid4()),
            conversation_id=conversation_id,
            request_id=str(request.request_id),
            position=(
                db.scalar(
                    select(func.max(AgentMessage.position)).where(
                        AgentMessage.conversation_id == conversation_id
                    )
                )
                or 0
            )
            + 1,
            prompt=request.message,
            expires_at=now() + timedelta(seconds=settings.timeout_seconds + 10),
        )
        db.add(row)
        conversation.title = (
            request.message[:80]
            if conversation.title == "New conversation"
            else conversation.title
        )
        conversation.updated_at = now()
        db.flush()
        return message_view(row)


def finish(
    conversation_id: str,
    principal: int,
    message_id: str,
    answer: str,
    sources: list[ChatSource],
    degraded: bool,
    status: Literal["running", "completed", "partial", "failed", "cancelled"],
    evidence_refs: list[str] | None = None,
) -> None:
    # A stale or cancelled run cannot overwrite a terminal message or newer turn.
    with SessionLocal() as db, db.begin():
        # Retain the human initiator while omitting all conversation content.
        actor = db.get(User, principal)
        if actor is not None:
            set_audit_actor(db, actor)
        try:
            conversation = owned(db, conversation_id, principal, True)
        except HTTPException as error:
            # A response finishing after chat deletion must never recreate the history.
            if error.status_code == 404:
                return
            raise
        row = db.get(AgentMessage, message_id)
        if (
            row is None
            or row.conversation_id != conversation_id
            or row.status != "running"
        ):
            return
        if row.expires_at < now():
            status = "cancelled"
        row.status = status
        row.evidence_refs = evidence_refs or []
        row.answer = answer if status in {"completed", "partial"} else ""
        row.sources = (
            [source.model_dump(mode="json") for source in sources]
            if status in {"completed", "partial"}
            else []
        )
        row.degraded = degraded
        conversation.updated_at = now()
