"""Verify the DAP seed plan and prerequisite failures without database access."""

from unittest.mock import MagicMock

import pytest

from scripts.seed_application_domains_and_daps import DEFINITIONS, seed
from scripts.seed_reference_data import DOMAINS


def test_seed_definitions_cover_each_canonical_domain_once() -> None:
    """Keep the demo plan aligned with the actual reference Data Domain keys."""
    assert len(DOMAINS) == len(DEFINITIONS) == 18
    assert [definition.domain_key for definition in DEFINITIONS] == [
        domain.key for domain in DOMAINS
    ]
    assert len(
        {definition.application_domain_name for definition in DEFINITIONS}
    ) == len(DOMAINS)
    assert len({definition.source_system_code for definition in DEFINITIONS}) == 1
    assert len({definition.source_system_name for definition in DEFINITIONS}) == 1


def test_seed_reports_a_missing_prerequisite_without_creating_data() -> None:
    """A missing canonical Data Domain stops before any demo records are written."""
    db = MagicMock()
    db.scalars.return_value = []

    with pytest.raises(
        RuntimeError,
        match="Expected exactly one existing Data Domain 'Customer'",
    ):
        seed(db)

    db.add.assert_not_called()
