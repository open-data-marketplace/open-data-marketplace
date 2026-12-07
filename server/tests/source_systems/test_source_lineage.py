"""Explicit provider contracts do not imply native REST support or invent Assets."""

import pytest
from pydantic import ValidationError

from app.connectors.lineage import (
    FileLineageProvider,
    LineageFile,
    LineageIdentity,
    LineageObservation,
    UnsupportedLineageProvider,
)
from app.source_systems.lineage_schemas import SourceLineageSettings
from app.unity_catalog.connector.lineage import unity_lineage_capability

UP = "unity_catalog://source/customer_data/customer_core/customer_profile"
DOWN = "unity_catalog://source/finance_ledger/general_ledger/ledger_entry"


def observation(**changes):
    # Explicit test intent defines direction; names themselves never establish a data dependency.
    return LineageObservation(
        upstream=LineageIdentity(qualified_name=UP),
        downstream=LineageIdentity(qualified_name=DOWN),
        **changes,
    )


@pytest.mark.parametrize(
    "name",
    [
        "orders",
        "catalog.schema.table",
        "unity_catalog://source",
        "unity_catalog://user:secret@source/schema/table",
        UP + "?secret=value",
    ],
)
def test_unqualified_or_credential_bearing_identity_is_rejected(name):
    # Connector identity resolution cannot fall back to unqualified or secret-bearing text.
    with pytest.raises(ValidationError):
        LineageIdentity(qualified_name=name)


def test_default_off_and_unsupported_is_not_successful_empty():
    # Metadata availability alone never enables lineage or reports misleading success.
    assert not SourceLineageSettings().import_lineage
    cap = unity_lineage_capability()
    assert cap.supported and cap.fixture_available
    assert cap.provider == "unity_catalog_dependencies"
    result = list(
        UnsupportedLineageProvider().fetch(
            (), is_cancelled=lambda: False, timeout_seconds=1
        )
    )
    assert result[0].status == "unsupported" and not result[0].complete
    empty = FileLineageProvider(
        LineageFile(version=1, provider_id="explicit", observations=[])
    )
    page = list(empty.fetch((), is_cancelled=lambda: False, timeout_seconds=1))[0]
    assert page.status == "success" and page.complete


def test_file_direction_pagination_and_cancellation():
    # Both selected endpoints can produce the same observation; shared import deduplicates its stable key.
    row = observation()
    provider = FileLineageProvider(
        LineageFile(version=1, provider_id="explicit", observations=[row] * 101)
    )
    pages = list(
        provider.fetch((row.upstream,), is_cancelled=lambda: False, timeout_seconds=1)
    )
    assert [len(p.observations) for p in pages] == [100, 1]
    assert pages[-1].complete and pages[0].next_cursor
    assert pages[0].observations[0].upstream.qualified_name == UP
    assert (
        list(
            provider.fetch(
                (row.downstream,), is_cancelled=lambda: True, timeout_seconds=1
            )
        )[0].status
        == "cancelled"
    )
    assert row.key() == observation(evidence="updated descriptive evidence").key()


def test_partial_file_never_claims_authoritative_completeness():
    # Partial provider coverage cannot authorize evidence retirement.
    row = observation()
    provider = FileLineageProvider(
        LineageFile(
            version=1, provider_id="explicit", complete=False, observations=[row]
        )
    )
    page = list(
        provider.fetch((row.upstream,), is_cancelled=lambda: False, timeout_seconds=1)
    )[0]
    assert page.status == "partial" and not page.complete
    with pytest.raises(ValidationError):
        SourceLineageSettings(import_lineage=True, provider="fixture_file")


def test_file_bound_and_optional_evidence_identity():
    # A document cannot bypass bounded provider selection or create a new observation by changing descriptive evidence.
    row = observation(observation_id="stable-observation")
    with pytest.raises(ValidationError):
        LineageFile(version=1, provider_id="too-large", observations=[row] * 2001)
    assert (
        row.key()
        == observation(observation_id="stable-observation", evidence="revised").key()
    )
