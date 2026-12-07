"""Guard versioned definitions and the result rules without changing a database."""

from collections import namedtuple
from typing import cast

from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.data_management_maturity.metric_catalogue import BY_ID, DEFINITIONS
from app.data_management_maturity.metric_measurement import _population, _result

CountRow = namedtuple("CountRow", "classification count qualified")


class CountSession:
    """Supply grouped root counts to test presentation independently of MySQL."""

    def __init__(self, rows: list[CountRow]) -> None:
        self.rows = rows

    def execute(self, _query):
        return self

    def all(self) -> list[CountRow]:
        return self.rows


def test_catalogue_has_one_versioned_contract_per_shared_metric():
    """Every executable selector has metadata for its consumers."""
    assert len(DEFINITIONS) == len(BY_ID) == 3
    assert {definition.definition_version for definition in DEFINITIONS} == {"1.0.0"}
    assert all(definition.acceptance_example for definition in DEFINITIONS)


def test_zero_denominator_is_not_applicable_and_retains_exact_counts():
    """An empty population cannot be ranked as zero percent."""
    result = _result(
        cast(Session, CountSession([])),
        "data_product.registered_reuse_pct",
        _population("data_product.registered_reuse_pct").subquery(),
        [],
        [],
        True,
        True,
    )
    assert (result.numerator, result.denominator, result.percentage) == (0, 0, None)
    assert result.measurement_status == "not_applicable"
    assert result.completeness == "complete"


def test_partial_cde_coverage_qualifies_for_headline():
    """A checked subset is configured coverage, even when not every Asset is checked."""
    result = _result(
        cast(
            Session,
            CountSession(
                [CountRow("unmapped", 1, 0), CountRow("partial_coverage", 1, 1)]
            ),
        ),
        "cde.configured_quality_coverage_pct",
        _population("cde.configured_quality_coverage_pct").subquery(),
        [4],
        [4],
        False,
        False,
    )
    assert (result.numerator, result.denominator, str(result.percentage)) == (
        1,
        2,
        "50.0",
    )
    assert result.breakdowns == {"unmapped": 1, "partial_coverage": 1}


def test_sql_paths_do_not_infer_contract_or_product_asset_mapping():
    """The checked queries follow only relationships in the catalogue contract."""
    product = str(
        _population("data_product.registered_reuse_pct").compile(
            dialect=postgresql.dialect()
        )
    )
    cde = str(
        _population("cde.configured_quality_coverage_pct").compile(
            dialect=postgresql.dialect()
        )
    )
    assert "data_product_use_case" in product
    assert "data_use_contract" not in product
    assert "business_term_asset_mapping" in cde
    assert "data_product_business_term" not in cde
    assert "data_product_asset" not in cde
