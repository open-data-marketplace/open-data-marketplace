"""DBML syntax and logical translation fail explicitly before any persistence."""

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.logical_data_models.dbml_import_parser import parse_dbml
from app.logical_data_models.import_schemas import LogicalImportRequest


def test_notes_identifiers_inline_refs_and_composite_refs():
    # The same document covers business definitions, foreign identifiers and composite endpoint order.
    doc = parse_dbml("""
    Project customer { database_type: 'MySQL' }
    Enum category {
      personal
      business
    }
    Table party as p {
      id integer [pk, note: 'Party identifier']
      country varchar(2) [not null]
      kind category
      Note: 'Business party'
      indexes {
        (id, country) [pk]
      }
    }
    Table customer {
      id integer [pk]
      party_id integer [ref: > p.id, not null]
      country varchar(2)
    }
    Ref customer_party: customer.(party_id, country) > party.(id, country)
    """)
    assert doc.entities["party"].definition == "Business party"
    assert doc.entities["party"].columns[0].definition == "Party identifier"
    assert doc.entities["party"].columns[1].primary
    assert doc.entities["customer"].columns[1].foreign
    assert doc.references[0].target == "party"
    assert doc.references[1].source_columns == ["party_id", "country"]
    assert doc.enums == {"category": ["personal", "business"]}
    assert doc.warnings


@pytest.mark.parametrize(
    "content",
    [
        "",
        "Table a { id int",
        "Table a { id int }\nTable A { id int }",
        "Table a { id int }\nRef: a.missing > a.id",
        "Table a { id int }\nRef: a.id > missing.id",
        "Table a { id int }\nRef: a.(id, id) > a.id",
        "Table a { id int }\nTablePartial b { x int }",
        "Table a { id int [note: 'unclosed] }",
        "Table a { id varchar(invalid) }",
        "Table a { id int\nID int }",
    ],
)
def test_invalid_or_unsupported_structures_are_blocking(content: str):
    # Partial parsing must never approve a model that silently loses structure.
    with pytest.raises(HTTPException) as error:
        parse_dbml(content)
    assert error.value.status_code == 422
    assert "DBML line" in error.value.detail


def test_quoted_names_and_physical_settings_are_reported():
    # Definitions and quoted business names survive while non-logical design choices remain warnings.
    doc = parse_dbml("""Table "Customer Party" {
      "Party Id" int [pk, increment]
      balance decimal(18,2) [default: 0]
      note: 'Customer party'
    }""")
    assert doc.entities["Customer Party"].columns[1].data_type == "decimal(18,2)"
    assert len(doc.warnings) == 2


def test_import_request_requires_explicit_update_target():
    # Name similarity cannot select an update target or turn a create into an overwrite.
    with pytest.raises(ValidationError):
        LogicalImportRequest(
            name="Customer",
            data_domain_id=1,
            filename="c.dbml",
            content="Table c { id int }",
            mode="merge",
        )
    with pytest.raises(ValidationError):
        LogicalImportRequest(
            name="Customer",
            data_domain_id=1,
            filename="c.sql",
            content="Table c { id int }",
        )


@pytest.mark.parametrize("data_id,app_id", [(1, None), (None, 2), (1, 2)])
def test_import_accepts_either_or_both_domains(data_id, app_id):
    # Business governance and application context can be assigned independently.
    payload = LogicalImportRequest(
        name="Customer",
        data_domain_id=data_id,
        application_domain_id=app_id,
        filename="c.dbml",
        content="Table c { id int }",
    )
    assert payload.data_domain_id == data_id
    assert payload.application_domain_id == app_id


@pytest.mark.parametrize(
    "domains",
    [
        {},
        {"data_domain_id": None, "application_domain_id": None},
        {"data_domain_id": 0},
        {"application_domain_id": -1},
    ],
)
def test_import_rejects_missing_or_invalid_domain_links(domains):
    # Neither an absent assignment nor an invalid identifier meets the minimum domain requirement.
    with pytest.raises(ValidationError):
        LogicalImportRequest(
            name="Customer", filename="c.dbml", content="Table c { id int }", **domains
        )


def test_column_ceiling_is_enforced_before_parsing_later_columns(monkeypatch):
    # A small deployment budget proves early rejection without constructing a large import.
    from app.logical_data_models import dbml_import_parser as parser

    monkeypatch.setattr(parser, "MAX_IMPORT_COLUMNS", 2)
    with pytest.raises(HTTPException) as error:
        parser.parse_dbml(
            "Table a { first int\nsecond int\nthird int [unsupported: syntax] }"
        )
    assert "10,000 columns" in error.value.detail
