"""Private durable editor work, excluded from policy evaluation and scan snapshots."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.source_systems.catalog_schemas import (
    CatalogEditorContent,
    CatalogEditorRead,
    CatalogEditorUpdate,
)
from app.source_systems.catalog_session_model import CatalogEditorDraft
from app.source_systems.connection_service import _load
from app.source_systems.scan_service import (
    get_policy,
    policy_settings,
    require_policy_contribution,
)
from app.users.model import User


def _row(
    db: Session, source_id: int, policy_id: int, user_id: int, *, lock: bool = False
) -> CatalogEditorDraft | None:
    # Current locking reads prevent two browser tabs from overwriting the same private revision.
    if lock:
        # Reserve this user's buffer atomically without rewriting another tab's content.
        statement = insert(CatalogEditorDraft).values(
            source_system_id=source_id,
            policy_id=policy_id,
            user_id=user_id,
            revision=0,
            base_policy_revision=1,
            content=None,
        )
        # A no-op update retains the winning buffer's row lock until this transaction ends.
        db.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    CatalogEditorDraft.policy_id,
                    CatalogEditorDraft.user_id,
                ],
                set_={"id": CatalogEditorDraft.id},
            )
        )
    statement = (
        select(CatalogEditorDraft)
        .where(
            CatalogEditorDraft.source_system_id == source_id,
            CatalogEditorDraft.policy_id == policy_id,
            CatalogEditorDraft.user_id == user_id,
        )
        .execution_options(populate_existing=True)
    )
    return db.scalar(statement.with_for_update() if lock else statement)


def read(row: CatalogEditorDraft | None, policy_revision: int) -> CatalogEditorRead:
    # A missing buffer starts at revision zero; a cleared buffer retains its concurrency tombstone.
    return CatalogEditorRead(
        revision=row.revision if row else 0,
        base_policy_revision=row.base_policy_revision if row else policy_revision,
        content=CatalogEditorContent.model_validate(row.content)
        if row and row.content is not None
        else None,
    )


def get(db: Session, user: User, source_id: int, policy_id: int) -> CatalogEditorRead:
    # A caller can read only their own buffer after source and policy authorization succeeds.
    _load(source_id, db, user)
    policy = get_policy(db, source_id, policy_id)
    return read(_row(db, source_id, policy_id, user.id), policy.revision)


def save(
    db: Session, user: User, source_id: int, policy_id: int, data: CatalogEditorUpdate
) -> CatalogEditorRead:
    # Serialize private editor writes with executable mutations and publication, without changing policy revisions.
    source, _ = _load(source_id, db, user, for_update=True)
    policy = get_policy(db, source_id, policy_id, for_update=True)
    if policy.status != "draft":
        raise HTTPException(
            409,
            "This policy was published. Open the current editable draft before saving editor work.",
        )
    row = _row(db, source_id, policy_id, user.id, lock=True)
    content = data.content.model_dump(mode="json") if data.content else None
    if row is None and content is None and data.revision == 0:
        # Discarding a nonexistent actor-owned buffer is a read-only no-op, never creation of a new empty draft.
        return read(None, policy.revision)
    require_policy_contribution(
        db,
        user,
        source,
        policy_settings(db, policy).settings,
        CA.DISCARD_DRAFT if data.content is None else CA.EDIT,
        subject=CS.CATALOG_EDITOR_DRAFT,
        private_draft=data.content is None and row is not None,
    )
    # Retrying an acknowledged payload is safe even when its response was lost.
    if (
        row
        and row.revision > 0
        and row.content == content
        and row.base_policy_revision == data.base_policy_revision
    ):
        return read(row, policy.revision)
    if (row.revision if row else 0) != data.revision:
        raise HTTPException(
            409,
            detail={
                "code": "editor_draft_stale",
                "message": "This editor draft changed in another tab. Your local text is retained; reload the saved editor or explicitly keep this version.",
            },
        )
    if row is None:
        row = CatalogEditorDraft(
            source_system_id=source_id,
            policy_id=policy_id,
            user_id=user.id,
            revision=0,
            base_policy_revision=data.base_policy_revision,
        )
        db.add(row)
    row.content, row.base_policy_revision = content, data.base_policy_revision
    row.revision += 1
    db.flush()
    result = read(row, policy.revision)
    db.commit()
    return result


def clear_for_mutation(
    db: Session,
    user: User,
    source_id: int,
    policy_id: int,
    expected: int,
    policy_revision: int,
) -> CatalogEditorRead:
    # Rule persistence clears only the exact editor revision submitted by this browser, in the same transaction.
    row = _row(db, source_id, policy_id, user.id, lock=True)
    if (row.revision if row else 0) != expected:
        raise HTTPException(
            409,
            "Editor work changed in another tab. Reload its saved version before committing this rule.",
        )
    if row is None:
        row = CatalogEditorDraft(
            source_system_id=source_id,
            policy_id=policy_id,
            user_id=user.id,
            revision=0,
            base_policy_revision=policy_revision,
        )
        db.add(row)
    row.content, row.base_policy_revision = None, policy_revision
    row.revision += 1
    db.flush()
    return read(row, policy_revision)
