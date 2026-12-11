"""Workbook security and contract tests without substituting SQLite for persistence behavior."""

from io import BytesIO
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZipFile

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.core import workbook_xml
from app.glossaries.excel.schemas import RowPatch
from app.glossaries.excel.settings import ExcelSettings
from app.glossaries.excel.workbook import (
    COLUMNS,
    build_workbook,
    identity_payload,
    identity_valid,
    parse_workbook,
    signed,
)


def workbook_row(**changes):
    # A protected identity stays independent of editable business content.
    row = dict.fromkeys(COLUMNS)
    row.update(
        term_id="12",
        name="Customer",
        definition="Meaning",
        status="published",
        owner_email="owner@example.test",
        properties="[]",
        row_version="3",
        revision_id="8",
        archived="false",
    )
    row.update(changes)
    row["identity_token"] = signed(identity_payload(7, row))
    return row


def modify(content, callback):
    # Excel edits go through a real reader/writer, preserving every other protected workbook part.
    book = load_workbook(BytesIO(content))
    callback(book)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def test_workbook_format_and_signed_round_trip():
    # The three-sheet contract includes readable business columns, hidden concurrency metadata and supported dropdowns.
    row = workbook_row()
    content = build_workbook(7, [row])
    book = load_workbook(BytesIO(content))
    assert book.sheetnames == ["Business Terms", "Instructions", "Reference Data"]
    sheet = book["Business Terms"]
    assert sheet.freeze_panes == "C2" and sheet.auto_filter.ref == "A1:K2"
    assert sheet.column_dimensions["H"].hidden and sheet.column_dimensions["K"].hidden
    assert sheet["A2"].protection.locked and not sheet["B2"].protection.locked
    assert sheet["A1"].fill.fgColor.rgb.endswith("185C3A")
    assert list(sheet.data_validations.dataValidation)[0].formula1 == "TermStatuses"
    assert parse_workbook(content, 7, ExcelSettings()) == [(2, row)]
    book.close()


@pytest.mark.parametrize(
    "text",
    [
        '=HYPERLINK("https://evil.test","open")',
        "+SUM(1,1)",
        "-1+1",
        "@SUM(A1)",
        "\t=cmd|evil",
    ],
)
def test_generated_user_values_are_inert_strings(text):
    # All supported text fields, including diagnostics, retain exact literal content without spreadsheet execution.
    row = workbook_row(name=text, definition=text)
    content = build_workbook(7, [row], errors=[(2, "name", "example", text, text)])
    book = load_workbook(BytesIO(content), data_only=False)
    assert book["Business Terms"]["B2"].data_type == "s"
    assert book["Errors"]["D2"].data_type == "s"
    assert parse_workbook(content, 7, ExcelSettings())[0][1]["name"] == text
    book.close()


@pytest.mark.parametrize(
    "sheet,address",
    [("Business Terms", "C2"), ("Instructions", "A1"), ("Reference Data", "A2")],
)
def test_formula_cells_are_rejected_everywhere(sheet, address):
    # Informational and hidden sheets are not a back door for executable cells.
    content = modify(
        build_workbook(7, [workbook_row()]),
        lambda b: setattr(b[sheet][address], "value", "=1+1"),
    )
    with pytest.raises(HTTPException) as error:
        parse_workbook(content, 7, ExcelSettings())
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "kind", ["macro", "external", "entity", "invalid_xml", "compression"]
)
def test_untrusted_zip_parts_are_rejected(kind):
    # Bounded XML scanning rejects executable parts, external references and XML entity expansion before openpyxl.
    original = build_workbook(7, [])
    target = BytesIO()
    with (
        ZipFile(BytesIO(original)) as source,
        ZipFile(
            target, "w", ZIP_BZIP2 if kind == "compression" else ZIP_DEFLATED
        ) as output,
    ):
        for entry in source.infolist():
            value = source.read(entry)
            if kind == "external" and entry.filename == "_rels/.rels":
                value = b'<Relationships><Relationship TargetMode="External" Target="https://evil.test" /></Relationships>'
            if kind == "entity" and entry.filename == "xl/workbook.xml":
                value = b'<!DOCTYPE a [<!ENTITY secret SYSTEM "file:///etc/passwd">]><a>&secret;</a>'
            if kind == "invalid_xml" and entry.filename == "xl/workbook.xml":
                value = b"<broken"
            output.writestr(entry.filename, value)
        if kind == "macro":
            output.writestr("xl/vbaProject.bin", b"not executed")
    with pytest.raises(HTTPException) as error:
        parse_workbook(target.getvalue(), 7, ExcelSettings())
    assert error.value.status_code == 422


def test_file_expansion_row_and_excel_cell_limits():
    # Each deployment bound fails explicitly, never truncating a workbook or exporting only some terms.
    content = build_workbook(7, [workbook_row(), workbook_row(term_id="13")])
    for settings in (
        ExcelSettings(max_upload_bytes=1024),
        ExcelSettings(max_expanded_bytes=1024),
        ExcelSettings(max_rows=1),
    ):
        with pytest.raises(HTTPException) as error:
            parse_workbook(content, 7, settings)
        assert error.value.status_code == 413
    with pytest.raises(HTTPException):
        build_workbook(7, [workbook_row(definition="a" * 32768)])
    with pytest.raises(HTTPException):
        build_workbook(7, [workbook_row(definition="bad\x00text")])


def test_sparse_worksheet_columns_are_checked_before_reading_rows():
    # Instructions are free-form text but still obey the workbook's worksheet geometry.
    content = modify(
        build_workbook(7, [workbook_row()]),
        lambda book: book["Instructions"].cell(2, 65, "Extra note"),
    )
    with pytest.raises(HTTPException) as error:
        parse_workbook(content, 7, ExcelSettings())
    assert error.value.status_code == 413
    assert error.value.detail == {
        "code": "workbook_structure_limit",
        "message": "A worksheet row exceeds the 64-column limit.",
    }


@pytest.mark.parametrize("limit", ["MAX_XML_DEPTH", "MAX_XML_ELEMENTS"])
def test_xml_structure_is_bounded_even_inside_expanded_byte_budget(monkeypatch, limit):
    # Lower the budget for a small ordinary workbook without creating an oversized test artifact.
    content = build_workbook(7, [workbook_row()])
    monkeypatch.setattr(workbook_xml, limit, 2)
    with pytest.raises(HTTPException) as error:
        parse_workbook(content, 7, ExcelSettings())
    assert error.value.status_code == 413


@pytest.mark.parametrize("change", ["header", "sheet", "scope"])
def test_wrong_structure_and_scope_do_not_stage(change):
    # Imported templates are tied to their glossary and support only the documented attribute contract.
    def edit(book):
        # Model common user mistakes without touching any persistent data.
        if change == "header":
            book["Business Terms"]["B1"] = "Unsupported Attribute"
        elif change == "sheet":
            book.create_sheet("Extra")
        else:
            book["Reference Data"]["C2"] = "999"

    content = modify(build_workbook(7, []), edit)
    with pytest.raises(HTTPException):
        parse_workbook(content, 7, ExcelSettings())


def test_identity_token_and_remediation_protect_technical_fields():
    # Changing a version cannot convert a stale export into a reviewed update against the current revision.
    row = workbook_row()
    assert identity_valid(7, row)
    row["definition"] = "Editable content"
    assert identity_valid(7, row)
    row["row_version"] = "4"
    assert not identity_valid(7, row)
    with pytest.raises(ValueError):
        RowPatch.model_validate({"term_id": 999})


def test_empty_template_missing_properties_column_and_original_row_numbers():
    # Repeatable properties are optional in uploaded contracts; blank physical rows retain meaningful Excel numbering.
    content = build_workbook(7, [{}, workbook_row()])
    content = modify(content, lambda book: book["Business Terms"].delete_cols(7))
    parsed = parse_workbook(content, 7, ExcelSettings())
    assert parsed[0][0] == 3 and "properties" not in parsed[0][1]
    assert parse_workbook(build_workbook(7, []), 7, ExcelSettings()) == []


def test_large_but_bounded_workbook_round_trips():
    # Streaming workbook reading handles thousands of ordinary business rows within configured bounds.
    rows = [
        workbook_row(term_id=str(index + 1), name=f"Concept {index}")
        for index in range(1000)
    ]
    assert len(parse_workbook(build_workbook(7, rows), 7, ExcelSettings())) == 1000


def test_resolved_cell_budget_counts_repeated_values():
    # Repeated definitions must consume the resolved-data budget even when workbook compression is effective.
    content = build_workbook(
        7,
        [
            workbook_row(definition="x" * 900),
            workbook_row(term_id="13", definition="x" * 900),
        ],
    )
    with pytest.raises(HTTPException) as error:
        parse_workbook(content, 7, ExcelSettings(max_resolved_bytes=1024))
    assert error.value.status_code == 413
    assert error.value.detail == {
        "code": "resolved_file_limit",
        "message": "Workbook exceeds the configured resolved text limit.",
    }
