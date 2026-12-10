"""Registration and authentication contracts remain independent of provider namespace structure."""

import pytest
from pydantic import ValidationError

from app.connectors import ConnectorRegistry, create_default_registry
from app.connectors.errors import ConnectorConfigurationError
from app.connectors.models import (
    ConnectorAuthenticationMode,
    ConnectorConfiguration,
    ConnectorOptionField,
    DiscoveryScope,
)
from app.connectors.mysql import MySQLMetadataConnector
from app.connectors.mysql.mapping import MySQLSyncPolicy
from app.source_systems.schemas import SourceSystemConnectionTest, anonymous_connection
from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy


@pytest.mark.usefixtures("connector_registry_drivers")
def test_profiles_declare_complete_authentication_and_independent_workflows():
    # Catalog/schema structure does not grant business-domain mapping or change credential requirements.
    registry = create_default_registry()
    profiles = registry.configurations()
    # SQL warehouse enrichment executes within a Unity Source, without advertising a second Source form.
    assert {profile.code for profile in profiles} == set(
        registry.registered_types()
    ) - {"databricks_sql_warehouse"}
    assert registry.configuration("databricks_sql_warehouse") is None
    assert all(p.authentication_mode({}) is not None for p in profiles)
    duck = registry.configuration("duckdb")
    unity = registry.configuration("databricks_unity_catalog")
    assert duck and unity
    assert duck.flow == "database" and "catalog" in duck.container_kinds
    assert unity.flow == "catalog_mapping" and unity.review_container_kind == "catalog"
    anonymous = unity.authentication_mode({"authentication": "none"})
    assert anonymous is not None and anonymous.credential_kind == "none"
    assert unity.authentication_mode({"authentication": "unknown"}) is None


@pytest.mark.parametrize("authentication,allowed", [("none", True), ("bearer", False)])
@pytest.mark.usefixtures("connector_registry_drivers")
def test_server_authentication_requirement_agrees_with_registered_modes(
    authentication, allowed
):
    # Anonymous metadata access must be explicitly approved by the adapter and validated on the server.
    data = dict(
        connector_type="unity_catalog",
        host="localhost",
        port=8081,
        # Bearer cases must satisfy transport security before testing the separate credential requirement.
        connection_options_json={
            "protocol": "http" if authentication == "none" else "https",
            "authentication": authentication,
        },
    )
    if allowed:
        configuration = SourceSystemConnectionTest.model_validate(data)
        assert anonymous_connection(configuration)
    else:
        with pytest.raises(ValidationError, match="requires a credential"):
            SourceSystemConnectionTest.model_validate(data)
    with pytest.raises(ValidationError):
        SourceSystemConnectionTest.model_validate({**data, "connector_type": "mysql"})


def test_invalid_profiles_cannot_advertise_ambiguous_modes_or_empty_selects():
    # Generic renderers need a deterministic default, not a source-specific fallback.
    base = dict(
        code="example",
        name="Example",
        source_types=["example"],
        default_port=443,
        flow="database",
    )
    with pytest.raises(ValidationError, match="unique"):
        ConnectorConfiguration.model_validate(
            {
                **base,
                "authentication_modes": [
                    ConnectorAuthenticationMode(
                        code="same", label="A", credential_kind="token"
                    ),
                    ConnectorAuthenticationMode(
                        code="same", label="B", credential_kind="none"
                    ),
                ],
            }
        )
    with pytest.raises(ValidationError, match="Select fields"):
        ConnectorConfiguration.model_validate(
            {
                **base,
                "option_fields": [
                    ConnectorOptionField(
                        key="protocol", label="Protocol", kind="select"
                    )
                ],
            }
        )
    registry = ConnectorRegistry()
    profile = ConnectorConfiguration.model_validate(base)
    with pytest.raises(ConnectorConfigurationError):
        registry.register("other", MySQLMetadataConnector, configuration=profile)


def test_policy_contract_preserves_provider_and_legacy_update_boundaries():
    # Identity, move and ownership decisions are adapter hooks; orchestration needs no provider-name branching.
    scope = DiscoveryScope()
    mysql = MySQLSyncPolicy("source", scope, {})
    unity = UnityCatalogSyncPolicy("source", scope, {})
    assert not mysql.observed_parents_must_be_discovered
    assert not mysql.replace_owned_containment and not mysql.managed_field_ownership
    assert unity.observed_parents_must_be_discovered
    assert unity.replace_owned_containment and unity.managed_field_ownership
