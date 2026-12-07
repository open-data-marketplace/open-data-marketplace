"""Inline metadata editing within a Manual database or Table/View."""

from typing import cast

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.assets import manual_service as manual
from app.assets.history_service import HistoryCaptureError, finalize_history_unit
from app.assets.manual_schemas import (
    MANUAL_EDITOR_LIMIT,
    ManualAssetEditorRow,
    ManualAssetEditorSave,
)
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.source_systems.model import SourceSystem
from app.users.model import User


def _scope_rows(
    db: Session,
    source: SourceSystem,
    actor: User,
    parent_id: int | None,
    *,
    names: set[str] | None = None,
) -> list[Asset]:
    # The Manual Source represents the database; a parent scopes the editor to its direct Columns.
    statement = (
        select(Asset)
        .where(*manual._managed(source), Asset.status != "archived")
        .options(joinedload(Asset.asset_type))
        .order_by(Asset.id)
        .execution_options(populate_existing=True)
    )
    if parent_id is None:
        statement = statement.where(
            Asset.asset_type.has(AssetType.code.in_(("table", "view")))
        )
    else:
        parent = db.scalar(
            select(Asset).where(
                *manual._managed(source),
                Asset.id == parent_id,
                Asset.asset_type.has(AssetType.code.in_(("table", "view"))),
                Asset.status != "archived",
            )
        )
        if parent is None:
            raise HTTPException(404, "Editable Manual Table or View not found")
        manual._authorize(db, actor, parent, None)
        statement = statement.where(
            Asset.asset_type.has(AssetType.code == "column"),
            Asset.id.in_(
                select(AssetRelationship.target_asset_id)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.source_asset_id == parent.id,
                    AssetRelationshipType.code == "contains",
                )
            ),
        )
    if names is not None:
        statement = statement.where(
            Asset.external_qualified_name.in_(names)
        ).with_for_update(of=Asset)
    rows = list(db.scalars(statement.limit(MANUAL_EDITOR_LIMIT + 1)))
    if len(rows) > MANUAL_EDITOR_LIMIT:
        raise HTTPException(
            422,
            "This list exceeds 5,000 Assets. Use an Excel workbook for smaller groups of rows.",
        )
    return rows


def read(
    db: Session, actor: User, code: str, parent_id: int | None
) -> list[ManualAssetEditorRow]:
    # Both entry points use the same live custody and active-source checks.
    source = manual._scope(db, actor, code, write=True)
    rows = _scope_rows(db, source, actor, parent_id)
    result = [
        ManualAssetEditorRow(
            **manual._read(source, asset).model_dump(), name=asset.name
        )
        for asset in rows
    ]
    if parent_id is None:
        return sorted(
            result, key=lambda row: (row.name.casefold(), row.global_asset_name)
        )
    return sorted(
        result,
        key=lambda row: (
            row.ordinal_position is None,
            row.ordinal_position or 0,
            row.name.casefold(),
        ),
    )


def save(
    db: Session,
    actor: User,
    code: str,
    parent_id: int | None,
    data: ManualAssetEditorSave,
) -> None:
    # Validate the whole draft under the same source-first locks as workbook and individual edits.
    try:
        source = manual._scope(db, actor, code, write=True)
        prefix = f"{source.code}::"
        names = {edit.global_asset_name.removeprefix(prefix) for edit in data.edits}
        if len(names) != len(data.edits) or any(
            not edit.global_asset_name.startswith(prefix) for edit in data.edits
        ):
            raise HTTPException(
                422, "Use each Asset name once and keep it in the selected source."
            )
        assets = {
            cast(str, asset.external_qualified_name): asset
            for asset in _scope_rows(db, source, actor, parent_id, names=names)
        }
        if assets.keys() != names:
            raise HTTPException(
                409, "An Asset left the editor scope. Reload the list before saving."
            )
        for edit in data.edits:
            asset = assets[edit.global_asset_name.removeprefix(prefix)]
            manual._authorize(db, actor, asset, CA.EDIT)
            if edit.version != asset.updated_at.isoformat():
                raise HTTPException(
                    409,
                    f"{asset.name} changed since this editor was opened. Reload the list before saving.",
                )
            values = manual._metadata(edit, asset.asset_type.code)
            manual.stage_manual_metadata(
                db,
                asset,
                edit.model_dump(exclude_unset=True, include={"description"}),
                values,
            )
        finalize_history_unit(db)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (SQLAlchemyError, HistoryCaptureError):
        db.rollback()
        raise HTTPException(
            409, "No changes were saved. Reload the list and try again."
        ) from None
