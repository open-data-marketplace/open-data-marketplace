"""The signed Excel contract, formatting and bounded untrusted workbook parsing."""

import hashlib
import hmac
import json
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from app.core.config import encryption_key
from app.core.workbook_xml import (
    WorkbookExternalLink,
    WorkbookXmlLimit,
    validate_workbook_xml,
)
from app.glossaries.excel.settings import ExcelSettings

COLUMNS = {
    "term_id": "Business Term ID",
    "name": "Business Term Name",
    "definition": "Definition",
    "status": "Status",
    "owner_email": "Owner Email",
    "owner_name": "Owner Name",
    "properties": "Properties JSON",
    "row_version": "Row Version",
    "revision_id": "Revision ID",
    "archived": "Archived",
    "identity_token": "Identity Token",
}
EDITABLE = {"name", "definition", "status", "owner_email", "properties"}
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CONTRACT = "marketplace-glossary-v1"
STATUS_RANGE = "'Reference Data'!$A$2:$A$3"
CellValues = dict[str, str | None]


def fail(code: str, message: str, status: int = 422) -> None:
    # Structural failures are deliberately distinct from remediable row-level issues.
    raise HTTPException(status, {"code": code, "message": message})


def signed(values: object) -> str:
    # Reuse the application's configured signing secret, with a separate purpose from taxonomy previews.
    payload = json.dumps([CONTRACT, values], sort_keys=True, separators=(",", ":"))
    return hmac.new(
        encryption_key().get_secret_value().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def identity_payload(glossary_id: int, values: CellValues) -> list[object]:
    # Editable names, content and owner emails remain editable; only identity/concurrency metadata is signed.
    return [
        glossary_id,
        *[
            values.get(key)
            for key in ("term_id", "row_version", "revision_id", "archived")
        ],
    ]


def identity_valid(glossary_id: int, values: CellValues) -> bool:
    # Changed protected cells cannot be used to force an update against a newer identity/version.
    token = values.get("identity_token") or ""
    return hmac.compare_digest(token, signed(identity_payload(glossary_id, values)))


def put_text(cell, value: object) -> None:
    # Explicit string cells prevent Excel from interpreting user content as formulas, links or DDE commands.
    text = "" if value is None else str(value)
    if ILLEGAL_CHARACTERS_RE.search(text):
        fail(
            "unsupported_text",
            "A value contains characters that Excel cannot represent safely.",
        )
    if len(text) > 32767:
        fail(
            "excel_cell_limit",
            "A value exceeds Excel's 32,767-character cell limit; no content was truncated.",
        )
    cell.value = text
    cell.data_type = "s"
    cell.alignment = Alignment(vertical="top", wrap_text=True)


def build_workbook(
    glossary_id: int,
    rows: list[CellValues],
    *,
    errors: list[tuple[int, str, str, str, str]] | None = None,
) -> bytes:
    # A new workbook contains only reviewed text and reference values, never uploaded executable parts.
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Business Terms"
    sheet.append(list(COLUMNS.values()))
    sheet.freeze_panes = "C2"
    sheet.sheet_view.showGridLines = False
    widths = (18, 32, 70, 18, 34, 28, 46, 15, 15, 12, 20)
    for position, (key, width) in enumerate(zip(COLUMNS, widths, strict=True), start=1):
        letter = get_column_letter(position)
        sheet.column_dimensions[letter].width = width
        if key in {"row_version", "revision_id", "identity_token"}:
            sheet.column_dimensions[letter].hidden = True
        cell = sheet.cell(1, position)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="185C3A")
        cell.alignment = Alignment(wrap_text=True)
    for index, values in enumerate(rows, start=2):
        for position, key in enumerate(COLUMNS, start=1):
            cell = sheet.cell(index, position)
            put_text(cell, values.get(key))
            cell.protection = Protection(locked=key not in EDITABLE)
            if index % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F0F7F3")
        sheet.row_dimensions[index].height = 60
    sheet.auto_filter.ref = f"A1:K{max(2, sheet.max_row)}"
    sheet.row_dimensions[1].height = 30
    # New rows remain insertable; signed technical cells, rather than bypassable Excel passwords, enforce integrity.
    validation = DataValidation(type="list", formula1="TermStatuses", allow_blank=True)
    validation.errorTitle, validation.error = (
        "Invalid status",
        "Choose draft or published.",
    )
    validation.showErrorMessage = True
    sheet.add_data_validation(validation)
    validation.add("D2:D1048576")
    instructions = book.create_sheet("Instructions")
    lines = [
        "Marketplace — Business Glossary Excel round trip",
        "Edit Business Term Name, Definition, Status, Owner Email and Properties JSON only.",
        "Use the stable Business Term ID for updates. Blank ID and blank technical cells mean create. Missing rows never delete terms.",
        "New terms require Name, Definition (may be empty under existing term rules) and Owner Email. Blank new Status defaults to draft.",
        "Blank existing Status and Owner Email preserve the current editing status and owner. Owner Name is informational and never matches users.",
        "Owner Email matches existing users case-insensitively after trimming; unknown/ambiguous addresses are errors. Users are never created.",
        "Non-administrators create with their own email; only administrators reassign existing owners. Publication needs existing domain publication authority.",
        "A manager exports the working draft when present; readers export published content. Draft on a published term retains its public revision and opens a separate draft.",
        "Published means publish the reviewed working revision. Pending relationship changes must be reviewed/published through the normal term workflow first.",
        'Properties JSON is an ordered list, for example [{"name":"Source","value":"Finance"}]. An absent Properties JSON column preserves existing properties.',
        "IDs, versions, revision IDs, Archived and Identity Token are protected. Do not modify them. Archived terms may round-trip unchanged but cannot be edited here.",
        "Upload stages proposals only. Correct row issues, review the preview and commit with its current ETag. Concurrent changes require a fresh export.",
        "To replace an import, upload a corrected workbook as a new session; earlier sessions remain independent until expiry.",
        "Errors worksheets are informational. Formulas, macros, external links and embedded objects are rejected. No bulk deletion or glossary movement is supported.",
    ]
    for index, line in enumerate(lines, start=1):
        put_text(instructions.cell(index, 1), line)
        instructions.row_dimensions[index].height = 45
    instructions.column_dimensions["A"].width = 115
    instructions["A1"].font = Font(bold=True, size=16, color="185C3A")
    reference = book.create_sheet("Reference Data")
    for address, value in {
        "A1": "Status",
        "A2": "draft",
        "A3": "published",
        "C1": "Glossary ID",
        "C2": str(glossary_id),
        "D1": "Contract",
        "D2": CONTRACT,
        "E1": "Workbook Token",
        "E2": signed([glossary_id]),
    }.items():
        put_text(reference[address], value)
    reference.protection.sheet = True
    reference.sheet_state = "hidden"
    book.defined_names.add(DefinedName("TermStatuses", attr_text=STATUS_RANGE))
    if errors is not None:
        report = book.create_sheet("Errors")
        report.append(["Original Row", "Field", "Code", "Invalid Value", "Explanation"])
        for index, row in enumerate(errors, start=2):
            for col, value in enumerate(row, start=1):
                put_text(report.cell(index, col), value)
        report.freeze_panes = "A2"
        for column in ("B", "C", "D", "E"):
            report.column_dimensions[column].width = 45
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def parse_workbook(
    content: bytes, glossary_id: int, settings: ExcelSettings
) -> list[tuple[int, CellValues]]:
    # Bound ZIP expansion before XML parsing; defusedxml rejects DTD/entity attacks in every XML member.
    if len(content) > settings.max_upload_bytes:
        fail("file_too_large", "Workbook exceeds the configured upload limit.", 413)
    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 100 or len({entry.filename for entry in members}) != len(
                members
            ):
                fail(
                    "unsupported_workbook",
                    "Workbook contains too many or duplicate ZIP parts.",
                )
            if sum(entry.file_size for entry in members) > settings.max_expanded_bytes:
                fail(
                    "expanded_file_limit",
                    "Workbook exceeds the configured expanded size limit.",
                    413,
                )
            for entry in members:
                name = entry.filename
                if (
                    entry.flag_bits & 1
                    or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                    or ".." in name.split("/")
                    or name.startswith("/")
                    or not (name.endswith(".xml") or name.endswith(".rels"))
                    or any(
                        part in name.lower()
                        for part in (
                            "vba",
                            "externallink",
                            "embedding",
                            "activex",
                            "drawing",
                        )
                    )
                ):
                    fail(
                        "unsupported_workbook",
                        "Workbook parts must use standard Excel compression and contain no encryption, executables, links or embedded objects.",
                    )
                with archive.open(entry) as part:
                    validate_workbook_xml(part)
        book = load_workbook(
            BytesIO(content), read_only=True, data_only=False, keep_links=False
        )
        try:
            if set(book.sheetnames) - {
                "Business Terms",
                "Instructions",
                "Reference Data",
                "Errors",
            } or not {"Business Terms", "Instructions", "Reference Data"} <= set(
                book.sheetnames
            ):
                fail(
                    "workbook_structure",
                    "Use the Business Terms, Instructions and Reference Data sheets from the exported template.",
                )
            reference = book["Reference Data"]
            if (
                str(reference["C2"].value) != str(glossary_id)
                or reference["D2"].value != CONTRACT
                or not hmac.compare_digest(
                    str(reference["E2"].value or ""), signed([glossary_id])
                )
            ):
                fail(
                    "glossary_mismatch",
                    "Workbook belongs to another glossary or has changed protected reference metadata.",
                )
            if reference["A2"].value != "draft" or reference["A3"].value != "published":
                fail(
                    "protected_reference",
                    "The supported lifecycle values must not be modified.",
                )
            for name, definition in book.defined_names.items():
                if name != "TermStatuses" or definition.attr_text != STATUS_RANGE:
                    fail("unsupported_workbook", "Unsupported workbook defined names.")
            parsed = []
            # Scan every sheet, including informational sheets, so formulas cannot be smuggled into an error report.
            for sheet in book:
                sheet.reset_dimensions()
                if sheet.title != "Business Terms":
                    scanned = 0
                    for row in sheet.iter_rows():
                        scanned += 1
                        if scanned > settings.max_rows * 20 + 50:
                            fail(
                                "row_limit",
                                "Informational worksheet exceeds the configured limit.",
                                413,
                            )
                        for cell in row:
                            if cell.data_type == "f":
                                fail(
                                    "formula_not_allowed",
                                    "Formula cells are not supported.",
                                )
                    continue
                iterator = sheet.iter_rows()
                header = next(iterator, ())
                labels = [str(cell.value or "") for cell in header]
                if len(labels) != len(set(labels)) or any(
                    label not in COLUMNS.values() for label in labels
                ):
                    fail(
                        "unsupported_columns",
                        "Duplicate or unsupported Business Terms columns.",
                    )
                required = set(COLUMNS.values()) - {COLUMNS["properties"]}
                if not required <= set(labels):
                    fail(
                        "missing_columns",
                        "The workbook is missing required Business Terms columns.",
                    )
                keys = [
                    {label: key for key, label in COLUMNS.items()}[label]
                    for label in labels
                ]
                scanned = 0
                resolved_bytes = 0
                for number, row in enumerate(iterator, start=2):
                    scanned += 1
                    if scanned > settings.max_rows:
                        fail(
                            "row_limit",
                            "Workbook exceeds the configured row limit.",
                            413,
                        )
                    if len(row) > len(keys):
                        fail(
                            "unsupported_columns",
                            "Values outside the supported columns are not accepted.",
                        )
                    values: CellValues = {}
                    for key, cell in zip(keys, row, strict=False):
                        if cell.data_type == "f":
                            fail(
                                "formula_not_allowed",
                                f"Formula at row {number}, column {COLUMNS[key]} is not supported.",
                            )
                        value = None if cell.value is None else str(cell.value)
                        if value and len(value) > 32767:
                            fail(
                                "excel_cell_limit",
                                "A cell exceeds Excel's supported text limit.",
                            )
                        # Shared strings are cheap in XLSX but become separate staged cell values.
                        resolved_bytes += len(value.encode("utf-8")) if value else 0
                        if resolved_bytes > settings.max_resolved_bytes:
                            fail(
                                "resolved_file_limit",
                                "Workbook exceeds the configured resolved text limit.",
                                413,
                            )
                        values[key] = value
                    if any(value not in (None, "") for value in values.values()):
                        parsed.append((number, values))
            return parsed
        finally:
            book.close()
    except HTTPException:
        raise
    except WorkbookExternalLink as error:
        raise HTTPException(
            422, {"code": "external_link", "message": str(error)}
        ) from None
    except WorkbookXmlLimit as error:
        raise HTTPException(
            413, {"code": "workbook_structure_limit", "message": str(error)}
        ) from None
    except (
        BadZipFile,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        OverflowError,
        ParseError,
        DefusedXmlException,
        InvalidFileException,
        EOFError,
        RecursionError,
    ) as error:
        raise HTTPException(
            422,
            {
                "code": "invalid_workbook",
                "message": "The file is not a supported, readable .xlsx workbook.",
            },
        ) from error
