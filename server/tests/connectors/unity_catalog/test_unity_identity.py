"""Connector identity tokens, ambiguity preflight and identifier encoding are pure contracts."""

from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveryScope
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import (
    catalog_asset,
    column_assets,
    provider_identity,
    qualified_name,
    schema_asset,
    table_asset,
)
from tests.connectors.unity_catalog.test_unity_catalog_connector import (
    connector,
    fake_catalog_client,
)


def test_provider_identity_namespaces_case_and_mutable_locators():
    # Table/view share one provider identity namespace while catalogs/schemas remain independent.
    values = {
        provider_identity(kind, native)
        for kind in ("catalog", "schema", "object")
        for native in ("A", "a")
    }
    assert len(values) == 6
    a = table_asset(
        "source",
        "main",
        "sales",
        {"name": "first", "table_id": "A", "table_type": "EXTERNAL"},
        include_relationships=True,
    )
    b = table_asset(
        "source",
        "other",
        "moved",
        {"name": "renamed", "table_id": "A", "table_type": "VIEW"},
        include_relationships=True,
    )
    assert (
        a.external_id == b.external_id
        and a.external_qualified_name != b.external_qualified_name
    )


@pytest.mark.parametrize("native", ["", " ", "x" * 701])
def test_invalid_native_identity_is_not_silently_replaced_by_a_name_hash(native):
    # A supplied but invalid provider ID is missing evidence, not authority to use a weaker locator.
    with pytest.raises(ConnectorDiscoveryError):
        table_asset(
            "source",
            "main",
            "sales",
            {"name": "first", "table_id": native, "table_type": "VIEW"},
            include_relationships=True,
        )


def test_conflicting_aliases_are_rejected():
    # Providers cannot give two conflicting canonical identifiers for the same container.
    with pytest.raises(ConnectorDiscoveryError):
        catalog_asset("source", {"name": "main", "catalog_id": "A", "id": "B"})
    with pytest.raises(ConnectorDiscoveryError):
        schema_asset(
            "source",
            "main",
            {"name": "sales", "schema_id": "A", "id": "B"},
            include_relationships=True,
        )


def test_column_native_ids_are_parent_scoped_and_positions_are_not_identity():
    # Native IDs survive renames and reordering, but never bridge a different parent object identity.
    def columns(parent, name, position):
        return list(
            column_assets(
                "source",
                "main",
                "sales",
                {
                    "name": "first",
                    "table_id": parent,
                    "table_type": "VIEW",
                    "columns": [{"name": name, "column_id": 0, "position": position}],
                },
                include_relationships=True,
            )
        )

    first = columns("A", "old", 0)[0]
    renamed = columns("A", "new", 20)[0]
    replacement = columns("B", "old", 0)[0]
    assert (
        first.external_id == renamed.external_id
        and first.external_id != replacement.external_id
    )


def test_original_identifiers_are_uri_encoded_in_metadata_requests():
    # Spaces, percent signs, Unicode and slashes survive exactly; the request cannot change path/query structure.
    original = "catalog name.schema/name.Δ%?#"
    client = UnityCatalogRestClient(
        "localhost", 8081, "", timeout_seconds=1, protocol="http", authentication="none"
    )
    with patch.object(client, "_send", return_value={}) as send:
        client.get_table(original)
    request = send.call_args.args[0]
    parsed = urlsplit(request.full_url)
    assert parsed.path == "/api/2.1/unity-catalog/tables/" + quote(original, safe="")
    assert parsed.fragment == "" and parse_qs(parsed.query)["omit_columns"] == ["true"]
    assert qualified_name("source", "catalog name", "schema/name", "Δ%?#").endswith(
        "catalog%20name/schema%2Fname/%CE%94%25%3F%23"
    )


def test_conflicting_same_id_types_are_held_before_any_asset_can_move():
    # Contradictory pages cannot mutate a prior Asset based on whichever row arrived first.
    fake = fake_catalog_client()
    fake.list_tables.return_value = iter(
        [
            {"name": "first", "table_id": "A", "table_type": kind, "columns": []}
            for kind in ("VIEW", "EXTERNAL")
        ]
    )
    batches = list(connector(fake, batch_size=1).discover(DiscoveryScope()))
    assert not any(
        a.asset_type_code in {"table", "view", "column"}
        for b in batches
        for a in b.assets
    )
    assert not batches[-1].is_complete
    assert any(
        e.diagnostic == "ambiguous_identity" for b in batches for e in b.enumerations
    )
