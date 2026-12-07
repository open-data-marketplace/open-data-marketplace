"""True source-discovery integration tests against the external isolated MySQL 8 provider.

Only explicitly named fixture tables/views are created and dropped in *_test.
No repository Session is used to scan the source.
"""

from collections.abc import Generator
from types import GeneratorType
from unittest.mock import patch
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import event, text

from app.connectors.errors import ConnectorDiscoveryError, ConnectorPermissionError
from app.connectors.models import DiscoveryScope
from app.connectors.mysql import MySQLMetadataConnector
from app.connectors.mysql.mapping import qualified_name
from app.source_systems.model import SourceSystemConnection
from app.source_systems.schemas import (
    MySQLConnectionOptions,
    SourceSystemConnectionRead,
)
from tests.json_assertions import (
    json_bool,
    json_list,
    json_number,
    json_object,
    json_string,
)


@pytest.fixture
def source(
    request: pytest.FixtureRequest,
    external_mysql_engine,
) -> Generator[
    tuple[SourceSystemConnectionRead, SecretStr, dict[str, str]], None, None
]:
    engine = external_mysql_engine
    # Fixed source names retain regressions for multi-table dictionary scans; other tests use fresh names.
    suffix = request.param if hasattr(request, "param") else uuid4().hex[:12]
    assert isinstance(suffix, str)
    prefix = f"discovery_{suffix}"
    names = {
        "parent": f"{prefix}_parent",
        "child": f"{prefix}_child",
        "view": f"{prefix}_view",
        "odd": f"{prefix}_odd% name",
        "fk": f"{prefix}_fk",
    }
    quote = engine.dialect.identifier_preparer.quote_identifier
    parent, child, view, odd = (
        quote(names[key]) for key in ("parent", "child", "view", "odd")
    )
    try:
        with engine.begin() as db:
            db.execute(
                text(f"""
                CREATE TABLE {parent} (
                    tenant_id INT UNSIGNED NOT NULL,
                    id BIGINT UNSIGNED NOT NULL COMMENT 'Source identifier',
                    label VARCHAR(80) NULL COMMENT 'Customer label',
                    PRIMARY KEY (tenant_id, id)
                ) ENGINE=InnoDB COMMENT='Parent source comment'
            """)
            )
            db.execute(
                text(f"""
                CREATE TABLE {child} (
                    tenant_id INT UNSIGNED NOT NULL,
                    id BIGINT UNSIGNED NOT NULL,
                    customer_id BIGINT UNSIGNED NULL,
                    amount DECIMAL(12,3) NOT NULL DEFAULT 0.125 COMMENT 'Amount comment',
                    happened_at DATETIME(6) NULL,
                    payload JSON NULL,
                    note VARCHAR(120) NULL,
                    PRIMARY KEY (tenant_id, id),
                    CONSTRAINT {quote(names["fk"])} FOREIGN KEY (tenant_id, customer_id)
                      REFERENCES {parent} (tenant_id, id)
                      ON UPDATE CASCADE ON DELETE RESTRICT,
                    INDEX ix_note (note(12)) COMMENT 'Prefix index comment',
                    UNIQUE INDEX ux_note (note),
                    INDEX ix_expression ((lower(note)))
                ) ENGINE=InnoDB COMMENT='Child source comment'
            """)
            )
            db.execute(
                text(
                    f"CREATE SQL SECURITY INVOKER VIEW {view} AS SELECT id, label FROM {parent}"
                )
            )
            db.execute(
                text(
                    f"CREATE TABLE {odd} (`a/b%` INT NULL COMMENT 'Escaped identifier')"
                )
            )
        url = engine.url
        configuration = SourceSystemConnectionRead.model_validate(
            SourceSystemConnection(
                id=1,
                source_system_id=1,
                connector_type="mysql",
                host=url.host,
                port=url.port or 3306,
                database_name=url.database,
                username=url.username,
                is_enabled=True,
                credential_version=1,
                ssl_mode="disabled",
            )
        )
        yield configuration, SecretStr(url.password or ""), names
    finally:
        with engine.begin() as db:
            db.execute(text(f"DROP VIEW IF EXISTS {view}"))
            for table in (child, parent, odd):
                db.execute(text(f"DROP TABLE IF EXISTS {table}"))


@pytest.mark.parametrize("source", ["2a322194a8fd", "f5abe91864ef"], indirect=True)
@pytest.mark.parametrize("batch_size", [1, 17, 100])
def test_composite_keys_stay_with_their_table_across_discovery_pages(
    source, batch_size: int
) -> None:
    # Each table keeps all key columns even when unrelated catalogue tables share its discovery page.
    config, password, names = source
    connector = MySQLMetadataConnector(
        config, password, "mysql_source", batch_size=batch_size
    )
    batches = list(
        connector.discover(DiscoveryScope(include_columns=False, include_indexes=False))
    )
    assert batches[-1].is_complete
    tables = {
        asset.name: asset
        for batch in batches
        for asset in batch.assets
        if asset.asset_type_code == "table"
    }
    for name in (names["parent"], names["child"]):
        metadata = json_object(tables[name].metadata_json)
        primary = json_object(metadata["primary_key"])
        assert json_list(primary["columns"]) == ["tenant_id", "id"]
    metadata = json_object(tables[names["child"]].metadata_json)
    foreign_keys = json_list(metadata["foreign_keys"])
    assert len(foreign_keys) == 1
    foreign = json_object(foreign_keys[0])
    assert foreign["name"] == names["fk"]
    assert foreign["columns"] == ["tenant_id", "customer_id"]
    assert foreign["referenced_columns"] == ["tenant_id", "id"]
    assert foreign["update_rule"] == "CASCADE"
    assert foreign["delete_rule"] == "RESTRICT"
    assert json_object(tables[names["parent"]].metadata_json)["foreign_keys"] == []


def test_database_tables_views_columns_keys_indexes_and_comments(source) -> None:
    config, password, names = source
    connector = MySQLMetadataConnector(config, password, "mysql_source", batch_size=17)
    result = connector.test_connection()
    assert (
        result.success
        and result.server_version is not None
        and result.server_version.startswith("8.")
    )
    batches = list(connector.discover(DiscoveryScope()))
    assert batches[-1].is_complete
    assert all(not batch.is_complete for batch in batches[:-1])
    assert all(len(batch.assets) <= 17 for batch in batches)
    assets = [asset for batch in batches for asset in batch.assets]
    edges = [edge for batch in batches for edge in batch.relationships]
    by_name = {asset.external_qualified_name: asset for asset in assets}
    assert len(by_name) == len(assets)
    database = config.database_name
    db_qn = qualified_name("mysql_source", database)
    assert by_name[db_qn].asset_type_code == "database"
    assert sum(asset.asset_type_code == "database" for asset in assets) == 1
    table_qn = qualified_name("mysql_source", database, names["child"])
    table = by_name[table_qn]
    assert table.asset_type_code == "table"
    assert json_string(table.attributes["table_type"]) == "BASE TABLE"
    assert json_number(table.attributes["row_count"]) >= 0
    table_metadata = json_object(table.metadata_json)
    assert json_bool(table_metadata["row_count_is_estimated"])
    assert json_string(table_metadata["engine"]) == "InnoDB"
    assert json_string(table_metadata["table_comment"]) == "Child source comment"
    assert table.description is None
    primary_key = json_object(table_metadata["primary_key"])
    assert tuple(json_string(value) for value in json_list(primary_key["columns"])) == (
        "tenant_id",
        "id",
    )
    fk = json_object(json_list(table_metadata["foreign_keys"])[0])
    assert json_string(fk["name"]) == names["fk"]
    assert tuple(json_string(value) for value in json_list(fk["columns"])) == (
        "tenant_id",
        "customer_id",
    )
    assert tuple(
        json_string(value) for value in json_list(fk["referenced_columns"])
    ) == ("tenant_id", "id")
    assert json_string(fk["referenced_database"]) == database
    assert json_string(fk["referenced_table"]) == names["parent"]
    assert json_string(fk["update_rule"]) == "CASCADE"
    assert json_string(fk["delete_rule"]) == "RESTRICT"
    mapping = json_object(json_list(fk["column_mappings"])[1])
    assert json_string(mapping["target_external_qualified_name"]) == (
        qualified_name("mysql_source", database, names["parent"], "id")
    )
    indexes = {
        json_string(index["name"]): index
        for index in (
            json_object(value) for value in json_list(table_metadata["indexes"])
        )
    }
    assert json_bool(indexes["PRIMARY"]["unique"])
    assert json_bool(json_object(indexes["ux_note"])["unique"])
    note_index = json_object(indexes["ix_note"])
    note_column = json_object(json_list(note_index["columns"])[0])
    assert json_number(note_column["prefix_length"]) == 12
    assert json_string(note_index["comment"]) == "Prefix index comment"
    expression_index = json_object(indexes["ix_expression"])
    expression_column = json_object(json_list(expression_index["columns"])[0])
    assert "lower" in json_string(expression_column["expression"]).lower()
    view_qn = qualified_name("mysql_source", database, names["view"])
    view = by_name[view_qn]
    assert view.asset_type_code == "view"
    assert view.attributes == {"view_type": "standard"}
    view_metadata = json_object(view.metadata_json)
    assert json_string(view_metadata["security_type"]) == "INVOKER"
    assert "view_definition" not in view_metadata
    assert "definer" not in view_metadata
    amount = by_name[qualified_name("mysql_source", database, names["child"], "amount")]
    assert amount.attributes == {
        "data_type": "decimal",
        "native_type": "decimal(12,3)",
        "nullable": False,
        "precision": 12,
        "scale": 3,
    }
    amount_metadata = json_object(amount.metadata_json)
    assert json_string(amount_metadata["column_default"]) == "0.125"
    assert json_string(amount_metadata["column_comment"]) == "Amount comment"
    unsigned = by_name[qualified_name("mysql_source", database, names["child"], "id")]
    assert json_string(unsigned.attributes["native_type"]) == "bigint unsigned"
    nullable = by_name[
        qualified_name("mysql_source", database, names["child"], "customer_id")
    ]
    assert json_bool(nullable.attributes["nullable"])
    timestamp = by_name[
        qualified_name("mysql_source", database, names["child"], "happened_at")
    ]
    assert json_number(json_object(timestamp.metadata_json)["datetime_precision"]) == 6
    assert (
        by_name[
            qualified_name("mysql_source", database, names["child"], "payload")
        ].attributes["data_type"]
        == "json"
    )
    assert (
        by_name[
            qualified_name("mysql_source", database, names["view"], "label")
        ].asset_type_code
        == "column"
    )
    odd_qn = qualified_name("mysql_source", database, names["odd"], "a/b%")
    assert by_name[odd_qn].name == "a/b%"
    assert "%2F" in odd_qn and "%25" in odd_qn
    assert all(edge.relationship_type_code == "contains" for edge in edges)
    assert any(
        edge.source_external_qualified_name == db_qn
        and edge.target_external_qualified_name == table_qn
        for edge in edges
    )
    assert all(
        edge.source_external_qualified_name in by_name
        and edge.target_external_qualified_name in by_name
        for edge in edges
    )
    again = list(connector.discover(DiscoveryScope()))
    assert [
        asset.external_qualified_name for batch in again for asset in batch.assets
    ] == [asset.external_qualified_name for asset in assets]
    assert [asset.external_id for batch in again for asset in batch.assets] == [
        asset.external_id for asset in assets
    ]


def test_scope_flags_and_view_definition_opt_in(source) -> None:
    config, password, names = source
    config = config.model_copy(
        update={
            "connection_options_json": None,
        }
    )
    batches = list(
        MySQLMetadataConnector(config, password, "source").discover(
            DiscoveryScope(
                include_tables=False,
                include_columns=False,
                include_indexes=False,
                include_relationships=False,
            )
        )
    )
    assert batches[-1].is_complete
    assert all(
        asset.asset_type_code in {"database", "view"}
        and asset.parent_external_qualified_name is None
        for batch in batches
        for asset in batch.assets
    )
    assert all(not batch.relationships for batch in batches)
    enabled = config.model_copy(
        update={
            "connection_options_json": MySQLConnectionOptions(
                include_view_definitions=True
            )
        }
    )
    view_assets = [
        asset
        for batch in MySQLMetadataConnector(enabled, password, "source").discover(
            DiscoveryScope(include_tables=False, include_columns=False)
        )
        for asset in batch.assets
        if asset.name == names["view"]
    ]
    view_metadata = json_object(view_assets[0].metadata_json)
    assert "select" in json_string(view_metadata["view_definition"]).lower()


def test_system_database_exclusion_explicit_inclusion_and_missing_scope(source) -> None:
    config, password, _ = source
    connector = MySQLMetadataConnector(config, password, "source")
    excluded = list(
        connector.discover(
            DiscoveryScope(
                databases=("information_schema", "mysql", "performance_schema", "sys"),
                include_tables=False,
                include_views=False,
            )
        )
    )
    assert not [asset for batch in excluded for asset in batch.assets]
    assert excluded[-1].is_complete
    included = config.model_copy(
        update={
            "connection_options_json": MySQLConnectionOptions(
                include_system_databases=True
            )
        }
    )
    batches = list(
        MySQLMetadataConnector(included, password, "source").discover(
            DiscoveryScope(
                databases=("information_schema",),
                include_tables=False,
                include_views=False,
            )
        )
    )
    assert batches[0].assets[0].name == "information_schema"
    with pytest.raises(ConnectorPermissionError):
        list(
            connector.discover(
                DiscoveryScope(databases=("missing_database_for_discovery",))
            )
        )
    assert [
        batch.is_complete for batch in connector.discover(DiscoveryScope(databases=()))
    ] == [True]


def test_column_queries_are_bounded_grouped_and_never_count_source_rows(source) -> None:
    config, password, _ = source
    connector = MySQLMetadataConnector(config, password, "source", batch_size=7)
    source_engine = connector._engine()
    statements: list[str] = []
    event.listen(
        source_engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, parameters, context, executemany: (
            statements.append(statement)
        ),
    )
    with patch.object(connector, "_engine", return_value=source_engine):
        batches = list(connector.discover(DiscoveryScope()))
    column_queries = [
        sql for sql in statements if "FROM INFORMATION_SCHEMA.COLUMNS" in sql
    ]
    assert column_queries
    assert all("LIMIT" in sql and " IN (" in sql for sql in column_queries)
    assert not any("COUNT(" in sql.upper() for sql in statements)
    assert all(len(batch.assets) <= 7 for batch in batches)
    assert not any("SELECT *" in sql.upper() for sql in statements)


def test_cancellation_and_closed_generator_dispose_source_connections(source) -> None:
    config, password, _ = source
    cancelled = False
    connector = MySQLMetadataConnector(
        config, password, "source", batch_size=2, is_cancelled=lambda: cancelled
    )
    source_engine = connector._engine()
    with (
        patch.object(connector, "_engine", return_value=source_engine),
        patch.object(source_engine, "dispose", wraps=source_engine.dispose) as dispose,
    ):
        scan = connector.discover(DiscoveryScope())
        assert not next(scan).is_complete
        cancelled = True
        remaining = list(scan)
        assert remaining[-1].warnings == ("Discovery cancelled",)
        assert not any(batch.is_complete for batch in remaining)
        dispose.assert_called_once()
    cancelled = False
    source_engine = connector._engine()
    with (
        patch.object(connector, "_engine", return_value=source_engine),
        patch.object(source_engine, "dispose", wraps=source_engine.dispose) as dispose,
    ):
        scan = connector.discover(DiscoveryScope())
        assert next(scan).assets
        assert isinstance(scan, GeneratorType)
        scan.close()
        dispose.assert_called_once()


def test_failure_after_discovery_started_leaves_only_incomplete_batches(source) -> None:
    config, password, _ = source
    connector = MySQLMetadataConnector(config, password, "source")
    source_engine = connector._engine()
    with (
        patch.object(connector, "_engine", return_value=source_engine),
        patch.object(
            connector, "_database_batches", side_effect=ConnectorDiscoveryError()
        ),
        patch.object(source_engine, "dispose", wraps=source_engine.dispose) as dispose,
    ):
        scan = connector.discover(DiscoveryScope())
        first = next(scan)
        assert first.assets and not first.is_complete
        with pytest.raises(ConnectorDiscoveryError):
            next(scan)
        dispose.assert_called_once()


def test_schemas_are_database_aliases_and_filters_intersect(source) -> None:
    config, password, _ = source
    connector = MySQLMetadataConnector(config, password, "source")
    batches = list(
        connector.discover(
            DiscoveryScope(
                schemas=(config.database_name,),
                include_tables=False,
                include_views=False,
            )
        )
    )
    assets = [asset for batch in batches for asset in batch.assets]
    assert len(assets) == 1 and assets[0].asset_type_code == "database"
    assert assets[0].name == config.database_name
    assert list(connector.discover(DiscoveryScope(schemas=())))[-1].is_complete
