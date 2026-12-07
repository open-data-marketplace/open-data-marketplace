"""Preview and atomically import Manual Asset workbooks."""

import hashlib
import hmac
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.assets import manual_service as manual
from app.assets.definition_schemas import AssetDefinitionIssue
from app.assets.definition_service import MAX_ROWS, WORKBOOK_ERRORS, open_asset_workbook
from app.assets.history_service import HistoryCaptureError, finalize_history_unit
from app.assets.manual_schemas import ManualAssetCreate
from app.assets.manual_workbook_schemas import (
    ManualWorkbookChange,
    ManualWorkbookPreview,
    ManualWorkbookResult,
    ManualWorkbookRow,
)
from app.assets.model import Asset, AssetRelationshipType, AssetType
from app.assets.service import is_managed_manual_asset
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import ContributionScope, require_contribution
from app.core.config import encryption_key
from app.source_systems.model import SourceSystem
from app.users.model import User

HEADERS = (
    "global_asset_name",
    "asset_type",
    "parent_global_asset_name",
    "description",
    "data_type",
    "nullable",
    "ordinal_position",
)


@dataclass
class Row:
    # Keep validated identifiers alongside original row numbering for review and commit.
    number: int
    data: ManualAssetCreate
    locator: str
    name: str


def template(db: Session, code: str, actor: User) -> bytes:
    # Match the seven-column review contract and give Excel users input dropdowns.
    manual._scope(db, actor, code, write=True)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Assets"
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    for index, width in enumerate((58, 15, 58, 40, 23, 13, 21), 1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="213653")
        sheet.column_dimensions[get_column_letter(index)].width = width
    for column, values in (("B", '"table,view,column"'), ("F", '"TRUE,FALSE"')):
        validation = DataValidation(
            type="list", formula1=values, allow_blank=True, showErrorMessage=True
        )
        sheet.add_data_validation(validation)
        validation.add(f"{column}2:{column}{MAX_ROWS + 1}")
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def _cell_values(values: Sequence[object]) -> ManualAssetCreate:
    # Excel blanks preserve metadata, and FALSE remains a supplied value.
    if any(value is not None for value in values[len(HEADERS) :]):
        raise ValueError("Only the seven template columns are allowed.")
    fields = {
        key: value
        for key, value in zip(HEADERS, values, strict=False)
        if value is not None and (not isinstance(value, str) or value.strip())
    }
    description = fields.get("description")
    if isinstance(description, str):
        fields["description"] = description.strip()
        if len(description.strip()) > 1000:
            raise ValueError("Description must be at most 1,000 characters.")
    nullable = fields.get("nullable")
    if isinstance(nullable, str) and nullable.upper() in {"TRUE", "FALSE"}:
        fields["nullable"] = nullable.upper() == "TRUE"
    ordinal = fields.get("ordinal_position")
    if isinstance(ordinal, float) and ordinal.is_integer():
        fields["ordinal_position"] = int(ordinal)
    try:
        return ManualAssetCreate.model_validate(fields)
    except ValidationError as exc:
        invalid = ", ".join(str(issue["loc"][0]) for issue in exc.errors())
        raise ValueError(f"Missing or invalid value for {invalid}.") from None


def _parse(
    source: SourceSystem, content: bytes
) -> tuple[list[Row], list[AssetDefinitionIssue]]:
    # Reuse the definition workbook ZIP validation and report Excel row numbers.
    rows: list[Row] = []
    issues: list[AssetDefinitionIssue] = []
    seen: set[str] = set()
    try:
        book = open_asset_workbook(content)
        try:
            if book.sheetnames != ["Assets"]:
                raise ValueError("Use one worksheet named Assets.")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            iterator = sheet.iter_rows()
            if tuple(cell.value for cell in next(iterator, ())) != HEADERS:
                raise ValueError(
                    "Keep the seven template headers in their original order."
                )
            for number, cells in enumerate(iterator, 2):
                if number > MAX_ROWS + 1:
                    raise ValueError("Use at most 5,000 data rows.")
                values = [cell.value for cell in cells]
                if all(value is None for value in values):
                    continue
                try:
                    if any(cell.data_type in {"f", "e"} for cell in cells):
                        raise ValueError(
                            "Formulas and Excel error values are unsupported."
                        )
                    data = _cell_values(values)
                    if data.global_asset_name in seen:
                        raise ValueError("Duplicate global Asset name.")
                    seen.add(data.global_asset_name)
                    locator, name = manual._locator(
                        source,
                        data.global_asset_name,
                        column=data.asset_type == "column",
                    )
                    manual._metadata(data, data.asset_type)
                    rows.append(Row(number, data, locator, name))
                except (ValueError, HTTPException) as exc:
                    message = exc.detail if isinstance(exc, HTTPException) else str(exc)
                    issues.append(AssetDefinitionIssue(row=number, message=message))
        finally:
            book.close()
    except WORKBOOK_ERRORS as exc:
        return [], [
            AssetDefinitionIssue(
                message=str(exc)
                if type(exc) is ValueError
                else "Choose a valid, unencrypted .xlsx workbook."
            )
        ]
    if not rows and not issues:
        issues.append(
            AssetDefinitionIssue(message="Add at least one Asset row to the template.")
        )
    return rows, issues


def _lookup(
    db: Session, source: SourceSystem, rows: list[Row], *, lock: bool
) -> dict[str, list[Asset]]:
    # Read only names in the attachment and the parents needed to validate those names.
    names = {row.locator for row in rows}
    names.update(
        name.removeprefix(f"{source.code}::")
        for row in rows
        if (name := row.data.parent_global_asset_name) is not None
    )
    found: dict[str, list[Asset]] = {}
    statement = (
        select(Asset)
        .where(
            Asset.source_system_id == source.id,
            Asset.external_qualified_name.in_(names),
        )
        .options(joinedload(Asset.asset_type))
        .order_by(Asset.id)
        .execution_options(include_excluded_assets=True, populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update(of=Asset)
    for asset in db.scalars(statement):
        qualified = f"{source.code}::{asset.external_qualified_name}"
        found.setdefault(qualified, []).append(asset)
    return found


def _existing(
    found: dict[str, list[Asset]], source: SourceSystem, name: str
) -> Asset | None:
    # Archived or legacy records reserve names and cannot be silently adopted.
    matches = found.get(name, [])
    if not matches:
        return None
    if len(matches) != 1 or not is_managed_manual_asset(matches[0], source):
        raise ValueError(
            "This name already belongs to an Asset outside Manual maintenance."
        )
    if matches[0].status == "archived":
        raise ValueError("This name is reserved by an archived Asset.")
    return matches[0]


def _review_parent(
    db: Session,
    actor: User,
    source: SourceSystem,
    row: Row,
    files: dict[str, Row],
    found: dict[str, list[Asset]],
) -> None:
    # A Column can use an existing parent or an object elsewhere in this workbook.
    parent = row.data.parent_global_asset_name
    if row.data.asset_type != "column":
        if parent is not None:
            raise ValueError(
                "Leave parent_global_asset_name blank for Tables and Views."
            )
        return
    if parent is None or parent != f"{source.code}::{row.locator.rsplit('/', 1)[0]}":
        raise ValueError("Column path must match its parent_global_asset_name.")
    existing = _existing(found, source, parent)
    if existing is not None:
        if existing.status != "active" or existing.asset_type.code not in (
            "table",
            "view",
        ):
            raise ValueError("The parent must be an active Table or View.")
        manual._authorize(db, actor, existing, CA.RELATIONSHIPS)
    elif parent not in files or files[parent].data.asset_type not in ("table", "view"):
        raise ValueError(
            "Parent Table or View was not found in this source or workbook."
        )


def _review(
    db: Session,
    source: SourceSystem,
    actor: User,
    content: bytes,
    *,
    lock: bool = False,
) -> tuple[
    ManualWorkbookPreview, list[Row], dict[str, list[Asset]], dict[str, AssetType]
]:
    # Review every nonblank row before enabling a commit.
    rows, issues = _parse(source, content)
    found = _lookup(db, source, rows, lock=lock)
    files = {row.data.global_asset_name: row for row in rows}
    types = {
        kind.code: kind
        for kind in db.scalars(
            select(AssetType).where(
                AssetType.code.in_(manual.KINDS), AssetType.is_active.is_(True)
            )
        )
    }
    contains = db.scalar(
        select(AssetRelationshipType).where(
            AssetRelationshipType.code == "contains",
            AssetRelationshipType.is_active.is_(True),
        )
    )
    preview = ManualWorkbookPreview(rows=[], issues=issues)
    for row in rows:
        data = row.data
        try:
            existing = _existing(found, source, data.global_asset_name)
            _review_parent(db, actor, source, row, files, found)
            if existing is not None:
                if existing.asset_type.code != data.asset_type:
                    raise ValueError("Asset type cannot change for an existing name.")
                manual._authorize(db, actor, existing, CA.EDIT)
            else:
                require_contribution(
                    db,
                    actor,
                    authorized=True,
                    action=CA.CREATE,
                    scopes=[ContributionScope(CS.DATA_ASSET, source.data_domain_id)],
                )
                if data.asset_type not in types:
                    raise ValueError("This Asset type is unavailable.")
                if data.asset_type == "column":
                    assert data.parent_global_asset_name is not None
                    parent = _existing(found, source, data.parent_global_asset_name)
                    parent_type = (
                        parent.asset_type
                        if parent is not None
                        else types.get(
                            files[data.parent_global_asset_name].data.asset_type
                        )
                    )
                    if (
                        contains is None
                        or parent_type is None
                        or (
                            contains.constraints
                            and not any(
                                rule.source_asset_type_id == parent_type.id
                                and rule.target_asset_type_id == types["column"].id
                                for rule in contains.constraints
                            )
                        )
                    ):
                        raise ValueError(
                            "Containment for this Column type is unavailable."
                        )
            supplied: dict[str, str | int | bool | None] = data.model_dump(
                include={"description", *manual.COLUMN_FIELDS}, exclude_unset=True
            )
            before = (
                dict(existing.metadata_json or {}, description=existing.description)
                if existing is not None
                else {}
            )
            changes = [
                ManualWorkbookChange(field=key, before=before.get(key), after=value)
                for key, value in supplied.items()
                if before.get(key) != value
            ]
            action = (
                "create" if existing is None else "update" if changes else "unchanged"
            )
            preview.rows.append(
                ManualWorkbookRow(
                    row=row.number,
                    global_asset_name=data.global_asset_name,
                    asset_type=data.asset_type,
                    action=action,
                    changes=changes,
                )
            )
            if action == "create":
                preview.created += 1
            elif action == "update":
                preview.updated += 1
            else:
                preview.unchanged += 1
        except (ValueError, HTTPException) as exc:
            message = exc.detail if isinstance(exc, HTTPException) else str(exc)
            issues.append(
                AssetDefinitionIssue(
                    row=row.number,
                    message=message
                    if isinstance(message, str)
                    else "Asset editing is unavailable in this scope.",
                )
            )
    preview.issues = sorted(issues, key=lambda issue: issue.row or 0)
    return preview, rows, found, types


def _signature(
    source: SourceSystem,
    actor: User,
    content: bytes,
    found: dict[str, list[Asset]],
    expires: int,
) -> str:
    # Bind the review to the attachment, source, actor, and versions of existing Assets and parents.
    payload = [
        "manual-assets-v1",
        source.id,
        actor.id,
        expires,
        hashlib.sha256(content).hexdigest(),
        source.data_domain_id,
        source.application_domain_id,
        sorted(
            (name, asset.id, asset.updated_at.isoformat())
            for name, assets in found.items()
            for asset in assets
        ),
    ]
    return hmac.new(
        encryption_key().get_secret_value().encode(),
        json.dumps(payload, separators=(",", ":")).encode(),
        hashlib.sha256,
    ).hexdigest()


def preview_workbook(
    db: Session, code: str, actor: User, content: bytes
) -> ManualWorkbookPreview:
    # Preview never stages Asset changes.
    source = manual._scope(db, actor, code, write=True)
    preview, _, found, _ = _review(db, source, actor, content)
    if not preview.issues:
        expires = int(time.time()) + 900
        preview.token = (
            f"{expires}.{_signature(source, actor, content, found, expires)}"
        )
    return preview


def import_workbook(
    db: Session,
    code: str,
    actor: User,
    content: bytes,
    token: str,
) -> ManualWorkbookResult:
    # Serialize with single-Asset writes and commit the entire reviewed workbook together.
    try:
        source = manual._scope(db, actor, code, write=True)
        preview, rows, found, types = _review(db, source, actor, content, lock=True)
        expiry, separator, signature = token.partition(".")
        if (
            preview.issues
            or not separator
            or not expiry.isascii()
            or not expiry.isdigit()
            or int(expiry) <= time.time()
            or not hmac.compare_digest(
                signature.encode(),
                _signature(source, actor, content, found, int(expiry)).encode(),
            )
        ):
            raise HTTPException(
                409,
                "The file or catalogue changed, or the review expired. Validate again.",
            )
        actions = {row.row: row.action for row in preview.rows}
        # Make newly created parents available regardless of their original Excel row order.
        for entry in sorted(rows, key=lambda row: row.data.asset_type == "column"):
            data = entry.data
            action = actions[entry.number]
            metadata = manual._metadata(data, data.asset_type)
            if action == "create":
                parent = (
                    found[data.parent_global_asset_name][0]
                    if data.parent_global_asset_name
                    else None
                )
                if parent is not None and parent.id is None:
                    # Assign IDs to newly staged parents within the transaction before linking Columns.
                    db.flush()
                asset = manual.stage_manual_asset(
                    db,
                    source,
                    types[data.asset_type],
                    entry.locator,
                    entry.name,
                    data.description,
                    metadata,
                    parent,
                )
                found[data.global_asset_name] = [asset]
            elif action == "update":
                asset = found[data.global_asset_name][0]
                fields = (
                    {"description": data.description}
                    if "description" in data.model_fields_set
                    else {}
                )
                manual.stage_manual_metadata(db, asset, fields, metadata)
        finalize_history_unit(db)
        db.commit()
        return ManualWorkbookResult(
            created=preview.created,
            updated=preview.updated,
            unchanged=preview.unchanged,
        )
    except HTTPException:
        db.rollback()
        raise
    except (SQLAlchemyError, HistoryCaptureError):
        db.rollback()
        raise HTTPException(
            409, "No Assets were imported. Validate the file again."
        ) from None
