"""Validate spreadsheet evidence as passive data without altering retained bytes."""

import csv
import re
from io import StringIO
from pathlib import PurePosixPath
from typing import IO
from unicodedata import category, normalize
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml.common import DefusedXmlException
from fastapi import HTTPException

from app.core.workbook_xml import bounded_xml_elements

CSV_TYPE = "text/csv"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SPREADSHEET_TYPES = {".csv": CSV_TYPE, ".xlsx": XLSX_TYPE}
LEGACY_TYPE = "application/vnd.ms-excel"
_MAX_WORKBOOK_PARTS = 100
_MAX_EXPANDED_BYTES = 25 * 1024 * 1024
_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml."
_PART_TYPES = {
    "xl/workbook.xml": _SHEET + "sheet.main+xml",
    "xl/styles.xml": _SHEET + "styles+xml",
    "xl/sharedStrings.xml": _SHEET + "sharedStrings+xml",
    "docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml",
    "docProps/app.xml": "application/vnd.openxmlformats-officedocument.extended-properties+xml",
    "docProps/custom.xml": "application/vnd.openxmlformats-officedocument.custom-properties+xml",
}
_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_RELATIONSHIP_TYPES = {
    *(
        _RELATIONSHIPS + name
        for name in (
            "officeDocument",
            "worksheet",
            "styles",
            "sharedStrings",
            "theme",
            "extended-properties",
            "custom-properties",
        )
    ),
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
}
_PACKAGE_TYPES = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_PACKAGE_RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_ROOT_TAGS = {
    "[Content_Types].xml": _PACKAGE_TYPES + "Types",
    "_rels/.rels": _PACKAGE_RELS + "Relationships",
    "xl/_rels/workbook.xml.rels": _PACKAGE_RELS + "Relationships",
    "xl/workbook.xml": _SPREADSHEET + "workbook",
    "xl/styles.xml": _SPREADSHEET + "styleSheet",
    "xl/sharedStrings.xml": _SPREADSHEET + "sst",
}


_ACTIVE_ELEMENTS = {
    "f",
    "formula",
    "formula1",
    "formula2",
    "definedname",
    "hyperlink",
    "hyperlinks",
    "externalreferences",
    "connections",
    "oleobjects",
    "controls",
    "drawing",
    "legacydrawing",
    "extlst",
    "alternatecontent",
    "conditionalformatting",
    "datavalidations",
}
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?")


def spreadsheet_extension(filename: str | None, media_type: str | None) -> str | None:
    # Stored filename and type both participate in download validation.
    extension = PurePosixPath(filename or "").suffix.lower()
    if extension == ".xls" or media_type == LEGACY_TYPE:
        return ".xls"
    if extension in SPREADSHEET_TYPES:
        return extension
    return next(
        (suffix for suffix, kind in SPREADSHEET_TYPES.items() if kind == media_type),
        None,
    )


def _validate_csv(content: IO[bytes]) -> None:
    # Reject binary/control bytes and alternate document signatures before inspecting fields.
    text = content.read().decode("utf-8-sig")
    if (
        re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text)
        or text.lstrip(" \r\n\t").startswith("ID;")
        or re.match(r"(?:<|sep\s*=|TABLE\s*\r?\n)", text.lstrip(' \r\n\t"'), re.I)
    ):
        raise ValueError("Unsupported CSV content")
    # Check common desktop CSV delimiters, including formula markers hidden by quoting or whitespace.
    for delimiter in (",", ";", "\t", "|"):
        for row in csv.reader(
            StringIO(text, newline=""), delimiter=delimiter, skipinitialspace=True
        ):
            for cell in row:
                value = normalize("NFKC", cell)
                start = next(
                    (
                        i
                        for i, character in enumerate(value)
                        if not character.isspace() and category(character) != "Cf"
                    ),
                    len(value),
                )
                value = value[start:]
                if value.startswith(("=", "+", "-", "@")) and not _NUMBER.fullmatch(
                    value.strip()
                ):
                    raise ValueError("Formula-like CSV cell")


def _part_type(name: str) -> str | None:
    # Only ordinary workbook, worksheet, style, text and document-property parts may be retained.
    if re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", name):
        return _SHEET + "worksheet+xml"
    if re.fullmatch(r"xl/theme/theme[0-9]+\.xml", name):
        return "application/vnd.openxmlformats-officedocument.theme+xml"
    return _PART_TYPES.get(name)


def _validate_xlsx(content: IO[bytes]) -> None:
    # Bound archive expansion and reject unknown parts before reading any XML.
    if content.read(4) != b"PK\x03\x04":
        raise ValueError("Expected an XLSX package")
    content.seek(0)
    with ZipFile(content) as archive:
        members = archive.infolist()
        names = {member.filename for member in members}
        manifests = {"[Content_Types].xml", "_rels/.rels", "xl/_rels/workbook.xml.rels"}
        if (
            len(members) > _MAX_WORKBOOK_PARTS
            or len(names) != len(members)
            or sum(member.file_size for member in members) > _MAX_EXPANDED_BYTES
            or not manifests | {"xl/workbook.xml"} <= names
            or not any(name.startswith("xl/worksheets/") for name in names)
            or any(
                member.flag_bits & 1
                or member.orig_filename != member.filename
                or member.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                or (
                    member.filename not in manifests
                    and _part_type(member.filename) is None
                )
                for member in members
            )
        ):
            raise ValueError("Unsupported workbook package")
        # Relationships and content declarations cannot reinterpret passive parts as executable ones.
        workbook_declaration = False
        for member in members:
            name = member.filename
            with archive.open(member) as xml:
                elements = bounded_xml_elements(xml)
                root = next(elements)
                expected = _ROOT_TAGS.get(name)
                if name.startswith("xl/worksheets/"):
                    expected = _SPREADSHEET + "worksheet"
                if expected is not None and root.tag != expected:
                    raise ValueError("Invalid workbook part")
                for element in elements:
                    tag = element.tag.rsplit("}", 1)[-1]
                    if tag.casefold() in _ACTIVE_ELEMENTS:
                        raise ValueError("Active worksheet content")
                    if tag == "Relationship":
                        target = element.get("Target", "")
                        base = "xl/" if name == "xl/_rels/workbook.xml.rels" else ""
                        part = target[1:] if target.startswith("/") else base + target
                        if (
                            name not in {"_rels/.rels", "xl/_rels/workbook.xml.rels"}
                            or element.get("TargetMode", "Internal") != "Internal"
                            or element.get("Type") not in _RELATIONSHIP_TYPES
                            or part not in names
                            or _part_type(part) is None
                        ):
                            raise ValueError("Unsupported workbook relationship")
                    elif tag == "Override":
                        part = element.get("PartName", "").removeprefix("/")
                        if (
                            part not in names
                            or _part_type(part) != element.get("ContentType")
                            or not _part_type(part)
                        ):
                            raise ValueError("Unsupported workbook content type")
                        workbook_declaration |= part == "xl/workbook.xml"
                    elif tag == "Default" and (
                        element.get("Extension"),
                        element.get("ContentType"),
                    ) not in {
                        ("xml", "application/xml"),
                        (
                            "rels",
                            "application/vnd.openxmlformats-package.relationships+xml",
                        ),
                    }:
                        raise ValueError("Unsupported default content type")
        if not workbook_declaration:
            raise ValueError("Workbook content declaration is missing")


def validate_spreadsheet(
    content: IO[bytes], extension: str, *, downloading: bool = False
) -> None:
    # Fail closed for legacy binary Excel and malformed or active data, with safe user guidance.
    try:
        if extension == ".csv":
            _validate_csv(content)
        elif extension == ".xlsx":
            _validate_xlsx(content)
        else:
            raise ValueError("Legacy Excel format")
    except (
        ValueError,
        csv.Error,
        BadZipFile,
        ParseError,
        DefusedXmlException,
        RuntimeError,
        NotImplementedError,
        OverflowError,
        EOFError,
        ZlibError,
    ):
        raise HTTPException(
            422,
            "This spreadsheet cannot be downloaded. Ask the uploader for a formula-free UTF-8 CSV or a values-only XLSX without links or embedded content."
            if downloading
            else "Use a formula-free UTF-8 CSV or a values-only XLSX without links or embedded content. Legacy XLS is unsupported.",
        ) from None
    content.seek(0)
