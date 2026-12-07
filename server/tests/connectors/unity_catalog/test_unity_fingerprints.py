"""Provider observation fingerprints preserve availability and meaningful order."""

import pytest

from app.unity_catalog.connector.fingerprints import fingerprint, source_document


def test_versioned_order_availability_and_scalar_values():
    # Key order is immaterial; missing, null, empty and redacted observations remain distinguishable.
    assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})
    values = [
        {},
        {"value": None},
        {"value": ""},
        {"value": []},
        {"value": {"availability": "redacted"}},
    ]
    assert len({fingerprint(v) for v in values}) == len(values)
    assert fingerprint([1, 2]) != fingerprint([2, 1])
    with pytest.raises(ValueError, match="version"):
        fingerprint({}, version=99)


def test_observation_timestamps_and_marketplace_fields_are_excluded():
    # Effective stewardship and observation bookkeeping cannot impersonate provider changes.
    payload = {
        "asset_type_code": "column",
        "name": "ExactCase",
        "attributes": {"nullable": True},
    }
    first = source_document(payload, ["name"], {})
    assert first == source_document(
        {**payload, "updated_at": "later", "data_owner_id": 7}, ["name"], {}
    )
    assert fingerprint(first) != fingerprint(
        source_document(payload, ["name", "description"], {})
    )


def test_application_state_equality_matches_legacy_json_without_weakening_source_hashes():
    # Legacy receipt equality is distinct from provider-observation fingerprint semantics.
    from app.unity_catalog.connector.fingerprints import application_fingerprint

    assert (
        application_fingerprint({"position": 1})
        == application_fingerprint({"position": 1.0})
        == application_fingerprint({"position": True})
    )
    assert len({fingerprint(value) for value in (1, 1.0, True)}) == 3
