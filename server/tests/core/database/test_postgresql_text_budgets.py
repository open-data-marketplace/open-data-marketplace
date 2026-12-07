"""Retain explicit payload and representation contracts independently of PostgreSQL TEXT."""

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.business_terms.schemas import WorkingRevisionWrite
from app.data_products.publication_schemas import (
    OutputElement,
    ProgrammaticOutputElement,
)
from app.logical_data_models.dbml_import_parser import parse_dbml
from app.logical_data_models.import_schemas import LogicalImportRequest
from app.semantic_index.representations.text import content_hash, normalize


@pytest.mark.parametrize("character", ["a", "é", "界", "😀"])
def test_business_term_definition_retains_its_utf8_api_budget(character: str) -> None:
    # Count encoded vocabulary bytes rather than rejecting valid text by character width.
    width = len(character.encode("utf-8"))
    definition = character * (65_535 // width) + "a" * (65_535 % width)
    assert (
        WorkingRevisionWrite(name="Meaning", definition=definition).definition
        == definition
    )
    with pytest.raises(ValidationError, match="65,535 UTF-8 bytes"):
        WorkingRevisionWrite(name="Meaning", definition=definition + "a")


@pytest.mark.parametrize("model", [OutputElement, ProgrammaticOutputElement])
@pytest.mark.parametrize("character", ["a", "é", "界", "😀"])
def test_publication_description_retains_its_utf8_profile_budget(
    model: type[OutputElement], character: str
) -> None:
    # Human and programmatic publication use the same explicit description budget.
    width = len(character.encode("utf-8"))
    description = character * (65_535 // width) + "a" * (65_535 % width)
    element = model(
        logical_name="Orders",
        kind="table",
        qualified_name="catalog.orders",
        description=description,
    )
    assert element.description == description
    with pytest.raises(ValidationError, match="65,535 UTF-8 bytes"):
        model(
            logical_name="Orders",
            kind="table",
            qualified_name="catalog.orders",
            description=description + "a",
        )


def test_publication_description_preserves_omit_and_explicit_clear_intents() -> None:
    # The retained text budget must not turn omission into an instruction to clear metadata.
    omitted = OutputElement(
        logical_name="Orders", kind="table", qualified_name="orders"
    )
    assert "description" not in omitted.model_fields_set
    for value in (None, "", " " * 65_536):
        explicit = OutputElement(
            logical_name="Orders",
            kind="table",
            qualified_name="orders",
            description=value,
        )
        assert "description" in explicit.model_fields_set
        assert explicit.description == value


@pytest.mark.parametrize("character", ["a", "é", "界", "😀"])
@pytest.mark.parametrize("attribute", [False, True], ids=["entity", "attribute"])
def test_dbml_definitions_retain_the_reviewed_import_byte_budget(
    character: str, attribute: bool
) -> None:
    # File-size acceptance does not allow one Entity or Attribute to exhaust the review budget.
    definition = character * (60_000 // len(character.encode("utf-8")))
    note = f"[note: '{definition}']" if attribute else f"\n Note: '{definition}'"
    parsed = parse_dbml(f"Table orders {{\n id int {note}\n}}")
    entity = parsed.entities["orders"]
    assert (
        entity.columns[0].definition if attribute else entity.definition
    ) == definition
    oversized_note = (
        f"[note: '{definition}a']" if attribute else f"\n Note: '{definition}a'"
    )
    with pytest.raises(HTTPException) as error:
        parse_dbml(f"Table orders {{\n id int {oversized_note}\n}}")
    assert error.value.status_code == 422
    assert "60 KB" in error.value.detail


def test_logical_model_import_description_has_independent_character_and_byte_budgets() -> (
    None
):
    # A multibyte description can reach the byte ceiling before reaching the character ceiling.
    for description in ("界" * 20_000, "😀" * 15_000):
        request = LogicalImportRequest(
            name="Orders",
            description=description,
            data_domain_id=1,
            filename="orders.dbml",
            content="Table orders { id int }",
        )
        assert request.description == description
    with pytest.raises(ValidationError, match="60 KB"):
        LogicalImportRequest(
            name="Orders",
            description="😀" * 15_000 + "a",
            data_domain_id=1,
            filename="orders.dbml",
            content="Table orders { id int }",
        )
    with pytest.raises(ValidationError, match="20000 characters"):
        LogicalImportRequest(
            name="Orders",
            description="a" * 20_001,
            data_domain_id=1,
            filename="orders.dbml",
            content="Table orders { id int }",
        )


@pytest.mark.parametrize("character", ["a", "é", "界", "😀"])
def test_representation_v2_byte_budget_keeps_complete_unicode_characters(
    character: str,
) -> None:
    # Unicode truncation must keep embedding input, persisted text and hashed text identical.
    normalized = normalize(character * 70_000, 100_000)
    assert normalized == character * (65_535 // len(character.encode("utf-8")))
    assert normalize(normalized, 100_000) == normalized
    assert normalize(character * 100, 7) == character * 7


@pytest.mark.parametrize(
    ("source", "maximum", "expected_hash"),
    [
        (
            "  Één  polis\r\n政策 😀  ",
            100,
            "d83ef8b3b8eefbadb448066fa7fd7eae9acff791b89fc1b1c35cc87da7b48bba",
        ),
        (
            "😀" * 20_000,
            100_000,
            "d327b38fbebff2f3c5240e9b42ac91997d08d79d965d803f9e7d18d710d6ebe6",
        ),
        (
            "界" * 22_000,
            100_000,
            "2e6b44399d9eada3478ae9e44035ada07793054883bba44e5982a6f4f84fe152",
        ),
    ],
    ids=["normalized-vocabulary", "partial-code-point", "exact-byte-ceiling"],
)
def test_representation_v2_hashes_remain_compatible(
    source: str, maximum: int, expected_hash: str
) -> None:
    # These fingerprints were captured before M06; clarifying budgets must not force a reindex.
    normalized = normalize(source, maximum)
    assert (
        content_hash(
            "business_term",
            "core",
            normalized,
            maximum=maximum,
            related_limit=25,
            metadata={"domain_id": 1},
        )
        == expected_hash
    )
