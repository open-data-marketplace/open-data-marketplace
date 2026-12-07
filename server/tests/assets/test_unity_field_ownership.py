"""Presence and audit-retention contracts for source-owned optional metadata."""

import pytest

from app.assets.source_metadata import unity_fields
from app.audit.changes import FieldChange, build_changes
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveryBatch
from app.unity_catalog.connector.mapping import table_asset


@pytest.mark.parametrize("comment", [None, "", "  ", "New comment"])
def test_comment_presence_survives_staging(comment):
    # The spool must not turn omitted provider fields into null updates after normalization.
    omitted = table_asset(
        "source",
        "catalog",
        "schema",
        {"name": "view", "table_type": "VIEW"},
        include_relationships=False,
    )
    present = table_asset(
        "source",
        "catalog",
        "schema",
        {"name": "view2", "table_type": "VIEW", "comment": comment},
        include_relationships=False,
    )
    batch = DiscoveryBatch(assets=(omitted, present), is_complete=True)
    staged = DiscoveryBatch.model_validate_json(
        batch.model_dump_json(exclude_unset=True)
    )
    assert "description" not in staged.assets[0].model_fields_set
    assert "description" in staged.assets[1].model_fields_set
    assert staged.assets[1].description == comment


def test_legacy_text_and_unavailable_properties_are_not_guessed_or_cleared():
    # Prior text has unknown authorship; retained technical observations remain separate from new observations.
    value = table_asset(
        "source",
        "catalog",
        "schema",
        {"name": "view", "table_type": "VIEW"},
        include_relationships=False,
    )
    previous = {
        "properties": {"view_definition": "restricted SQL"},
        "attributes": {"precision": 9},
    }
    result = unity_fields(previous, value, new=False)
    assert result["field_ownership"] == {"description": "preserved"}
    properties, attributes = result["properties"], result["attributes"]
    assert isinstance(properties, dict) and isinstance(attributes, dict)
    assert properties["view_definition"] == "restricted SQL"
    assert attributes["precision"] == 9
    assert "source_description" not in result
    assert unity_fields({}, value, new=True)["field_ownership"] == {
        "description": "source"
    }


def test_disabled_definition_is_not_parsed_and_explicit_enabled_null_is_preserved():
    # Embedded SQL is ignored before validation when collection is off; enabled null is a deliberate provider clear.
    payload = {
        "name": "view",
        "table_type": "VIEW",
        "view_definition": {"invalid": "restricted SQL"},
    }
    ignored = table_asset(
        "source", "catalog", "schema", payload, include_relationships=False
    )
    assert ignored.metadata_json is not None
    assert "view_definition" not in ignored.metadata_json
    with pytest.raises(ConnectorDiscoveryError):
        table_asset(
            "source",
            "catalog",
            "schema",
            payload,
            include_relationships=False,
            include_view_definitions=True,
        )
    cleared = table_asset(
        "source",
        "catalog",
        "schema",
        {**payload, "view_definition": None},
        include_relationships=False,
        include_view_definitions=True,
    )
    assert cleared.metadata_json is not None
    assert (
        "view_definition" in cleared.metadata_json
        and cleared.metadata_json["view_definition"] is None
    )


def test_definition_json_is_redacted_in_asset_audit_receipts():
    # Central audit history records changed fields without becoming a second SQL-definition store.
    changes = build_changes(
        "asset",
        {"metadata_json": FieldChange(None, {"view_definition": "restricted SQL"})},
    )
    assert changes["metadata_json"] == {"changed": True, "value_policy": "redacted"}
    assert "restricted SQL" not in str(changes)
