"""Bounded, all-or-nothing definition updates for one physical Asset hierarchy."""

import hashlib
import hmac
import json
import time
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.assets.access import require_asset_management
from app.assets.definition_schemas import (
    AssetDefinitionIssue,
    AssetDefinitionPreview,
    AssetDefinitionResult,
    AssetDefinitionRow,
)
from app.assets.history_service import (
    HistoryCaptureError,
    finalize_history_unit,
    stage_existing,
)
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.service import read_asset
from app.audit.service import set_audit_actor
from app.authorization.contributions import require_resource_contribution
from app.core.config import encryption_key
from app.core.workbook_xml import validate_workbook_xml
from app.users.model import User

HEADERS = ("global_asset_name", "description")
SUPPORTED_TYPES = {"catalog", "database", "schema", "table", "view", "column"}
MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
MAX_EXPANDED_BYTES = 25 * 1024 * 1024
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def global_asset_name(asset: Asset) -> str:
    # Source codes distinguish identical technical names registered in different systems.
    if asset.source_system is not None and asset.external_qualified_name:
        return f"{asset.source_system.code}::{asset.external_qualified_name}"
    return f"marketplace::asset/{asset.id}/{asset.name}"


def scope_assets(db: Session, asset_id: int, *, lock: bool = False) -> list[Asset]:
    # Follow containment only; lineage and other relationships never expand an import's authority.
    root = read_asset(asset_id, db)
    if root.asset_type.code not in SUPPORTED_TYPES:
        raise HTTPException(
            422,
            "Definitions support Databases, Catalogs, Schemas, Tables, Views and Columns.",
        )
    scope = (
        select(Asset.id)
        .where(Asset.id == asset_id)
        .cte("definition_scope", recursive=True)
    )
    scope = scope.union(
        select(AssetRelationship.target_asset_id)
        .join(scope, AssetRelationship.source_asset_id == scope.c.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .where(AssetRelationshipType.code == "contains")
    )
    query = (
        select(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.source_system))
        .where(Asset.id.in_(select(scope.c.id)))
        .order_by(Asset.id)
        .limit(MAX_ROWS + 1)
    )
    if lock:
        query = query.with_for_update(of=Asset)
    assets = list(db.scalars(query.execution_options(populate_existing=True)))
    if len(assets) > MAX_ROWS:
        raise HTTPException(
            413, "This hierarchy exceeds 5,000 Assets. Select a smaller scope."
        )
    return [asset for asset in assets if asset.asset_type.code in SUPPORTED_TYPES]


def export_definitions(db: Session, asset_id: int) -> bytes:
    # Export all supported descendants, independently of page filters and pagination.
    assets = scope_assets(db, asset_id)
    names = [global_asset_name(asset) for asset in assets]
    if len(names) != len(set(names)):
        raise HTTPException(409, "This scope contains ambiguous global Asset names.")
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Definitions"
    sheet.append(HEADERS)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="102B52")
    for asset, name in sorted(
        zip(assets, names, strict=True), key=lambda item: item[1]
    ):
        for column, value in enumerate((name, asset.description or ""), start=1):
            if len(value) > 32767 or ILLEGAL_CHARACTERS_RE.search(value):
                raise HTTPException(
                    422,
                    "An Asset contains text Excel cannot represent. No content was truncated.",
                )
            cell = sheet.cell(
                sheet.max_row + 1 if column == 1 else sheet.max_row, column
            )
            assert isinstance(cell, Cell)
            # Text cells preserve literal leading equals signs without creating Excel formulas.
            cell.value = value
            cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["A"].width = 80
    sheet.column_dimensions["B"].width = 100
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


WORKBOOK_ERRORS = (
    ValueError,
    BadZipFile,
    InvalidFileException,
    DefusedXmlException,
    ParseError,
    KeyError,
    OSError,
    TypeError,
    IndexError,
    OverflowError,
    NotImplementedError,
)


def open_asset_workbook(content: bytes):
    # Both Asset workbook workflows reject unsafe ZIP/XML parts before streaming rows.
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Choose an Excel workbook no larger than 5 MB.")
    with ZipFile(BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > 100 or len({entry.filename for entry in members}) != len(
            members
        ):
            raise ValueError("Workbook contains too many or duplicate ZIP parts.")
        if sum(entry.file_size for entry in members) > MAX_EXPANDED_BYTES:
            raise ValueError("Workbook expands beyond the supported 25 MB limit.")
        for entry in members:
            name = entry.filename.lower()
            if (
                entry.flag_bits & 1
                or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                or not name.endswith((".xml", ".rels"))
                or any(
                    part in name
                    for part in (
                        "vba",
                        "externallink",
                        "embedding",
                        "activex",
                        "drawing",
                    )
                )
            ):
                raise ValueError(
                    "Workbook parts must use standard Excel compression and contain no encryption, macros, links or embedded objects."
                )
            with archive.open(entry) as part:
                validate_workbook_xml(part)
    return load_workbook(
        BytesIO(content), read_only=True, data_only=False, keep_links=False
    )


def parse_workbook(
    content: bytes,
) -> tuple[list[tuple[int, str, str | None]], list[AssetDefinitionIssue]]:
    # Parse definition-only cells after validating the shared Asset workbook envelope.
    issues: list[AssetDefinitionIssue] = []
    rows: list[tuple[int, str, str | None]] = []
    try:
        book = open_asset_workbook(content)
        try:
            if len(book.sheetnames) != 1:
                raise ValueError("Use exactly one worksheet with two columns.")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            iterator = sheet.iter_rows()
            header = next(iterator, ())
            if tuple(cell.value for cell in header) != HEADERS:
                raise ValueError(
                    "Column headers must be exactly global_asset_name and description, in that order."
                )
            seen: set[str] = set()
            for number, cells in enumerate(iterator, start=2):
                if number > MAX_ROWS + 1:
                    raise ValueError(
                        "Use at most 5,000 rows. Remove trailing formatted rows if necessary."
                    )
                values = [cell.value for cell in cells]
                if not any(value is not None for value in values):
                    continue
                message = None
                name = values[0] if values else None
                description = values[1] if len(values) > 1 else None
                if any(cell.data_type == "f" for cell in cells):
                    message = "Formula cells are not supported. Use text values."
                elif any(value is not None for value in values[2:]):
                    message = "Only two columns are allowed."
                elif not isinstance(name, str) or not name:
                    message = "A global Asset name is required."
                elif name in seen:
                    message = "Duplicate global Asset name."
                elif description is not None and not isinstance(description, str):
                    message = "The description must be text."
                elif isinstance(description, str) and len(description.strip()) > 1000:
                    message = "The description exceeds 1,000 characters."
                if message:
                    issues.append(AssetDefinitionIssue(row=number, message=message))
                    continue
                assert isinstance(name, str)
                assert description is None or isinstance(description, str)
                seen.add(name)
                rows.append(
                    (number, name, description.strip() if description else None)
                )
            if not rows and not issues:
                raise ValueError("The workbook contains no Asset definitions.")
        finally:
            book.close()
    except WORKBOOK_ERRORS as exc:
        # Expected parsing failures become actionable messages without exposing internal exception details.
        message = (
            str(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, DefusedXmlException)
            else "Choose a valid, unencrypted .xlsx workbook."
        )
        return [], [AssetDefinitionIssue(message=message)]
    return rows, issues


def review(
    db: Session, asset_id: int, actor: User, content: bytes, *, lock: bool = False
) -> tuple[AssetDefinitionPreview, dict[str, Asset]]:
    # Every named Asset must be both in scope and writable before a batch can be confirmed.
    assets = scope_assets(db, asset_id, lock=lock)
    require_asset_management(
        db, actor, next(asset for asset in assets if asset.id == asset_id)
    )
    parsed, issues = parse_workbook(content)
    by_name: dict[str, Asset] = {}
    ambiguous: set[str] = set()
    for asset in assets:
        name = global_asset_name(asset)
        if name in by_name:
            ambiguous.add(name)
        by_name[name] = asset
    rows = []
    rights: dict[tuple[int | None, int | None], bool] = {}
    for number, name, description in parsed:
        asset = by_name.get(name)
        if asset is None or name in ambiguous:
            issues.append(
                AssetDefinitionIssue(
                    row=number,
                    message="Unknown, ambiguous or out-of-scope global Asset name.",
                )
            )
            continue
        # Assets sharing a Source and accountable Domain share authority; check each pair once per request.
        authority = (
            asset.source_system_id,
            asset.resolve_domain_id(asset.source_system),
        )
        if authority not in rights:
            try:
                require_asset_management(db, actor, asset)
                require_resource_contribution(db, actor, asset)
                rights[authority] = True
            except HTTPException:
                rights[authority] = False
        if not rights[authority]:
            issues.append(
                AssetDefinitionIssue(
                    row=number, message="Editing this Asset is not permitted."
                )
            )
            continue
        rows.append(
            AssetDefinitionRow(
                row=number,
                global_asset_name=name,
                current_description=asset.description,
                description=description or asset.description,
                action="blank"
                if not description
                else "unchanged"
                if description == asset.description
                else "changed",
            )
        )
    return AssetDefinitionPreview(
        rows=rows,
        issues=issues,
        changed=sum(row.action == "changed" for row in rows),
        unchanged=sum(row.action == "unchanged" for row in rows),
        blank=sum(row.action == "blank" for row in rows),
        token=None,
    ), by_name


def signature(
    asset_id: int, actor: User, content: bytes, assets: dict[str, Asset], expires: int
) -> str:
    # A purpose-specific signature binds the actor, file and current hierarchy versions without persisting a second catalogue.
    payload = [
        "asset-definitions-v1",
        asset_id,
        actor.id,
        expires,
        hashlib.sha256(content).hexdigest(),
        sorted(
            (name, asset.id, asset.updated_at.isoformat(), asset.description)
            for name, asset in assets.items()
        ),
    ]
    return hmac.new(
        encryption_key().get_secret_value().encode(),
        json.dumps(payload, separators=(",", ":")).encode(),
        hashlib.sha256,
    ).hexdigest()


def preview_definitions(
    db: Session, asset_id: int, actor: User, content: bytes
) -> AssetDefinitionPreview:
    # Validation is read-only; only a fully valid preview can authorize the later confirmation.
    preview, assets = review(db, asset_id, actor, content)
    if not preview.issues:
        expires = int(time.time()) + 900
        preview.token = (
            f"{expires}.{signature(asset_id, actor, content, assets, expires)}"
        )
    return preview


def import_definitions(
    db: Session, asset_id: int, actor: User, content: bytes, token: str
) -> AssetDefinitionResult:
    # Lock before checking the signed versions, and hold those locks through the single batch commit.
    try:
        preview, assets = review(db, asset_id, actor, content, lock=True)
        try:
            expiry, supplied = token.split(".")
            expires = int(expiry)
        except ValueError:
            raise HTTPException(
                409, "Validate the file again before importing."
            ) from None
        if (
            preview.issues
            or expires <= time.time()
            or not hmac.compare_digest(
                supplied, signature(asset_id, actor, content, assets, expires)
            )
        ):
            raise HTTPException(
                409,
                "The file, scope or Assets changed, or this preview expired. Validate the file again. No changes were saved.",
            )
        set_audit_actor(db, actor)
        for row in preview.rows:
            if row.action == "changed":
                asset = assets[row.global_asset_name]
                stage_existing(db, asset)
                asset.description = row.description
        finalize_history_unit(db)
        db.commit()
        return AssetDefinitionResult(updated=preview.changed)
    except HTTPException:
        db.rollback()
        raise
    except (SQLAlchemyError, HistoryCaptureError):
        db.rollback()
        raise HTTPException(
            409,
            "Definitions could not be saved. No changes were imported; validate the file again.",
        ) from None
