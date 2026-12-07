"""Unity Catalog demo seed checks against rollback-isolated PostgreSQL 8."""

from collections.abc import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.attribute_service import build_attributes
from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.connectors.models import DiscoveredAsset
from app.core.database.session import engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.unity_catalog.connector.mapping import (
    ColumnInfo,
    catalog_asset,
    column_asset,
    qualified_name,
    schema_asset,
    table_asset,
)
from app.users.model import User
from scripts.reference_asset_descriptions import description
from scripts.seed_unity_catalog_demo import (
    BRONZE,
    CATALOG_NAME,
    GOLD,
    SCHEMAS,
    SILVER,
    SOURCE_CODE,
    SOURCE_NAME,
    SOURCE_TYPE,
    ColumnDefinition,
    seed,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


def _mapped_column_asset(
    schema_name: str, table_name: str, column: ColumnDefinition, position: int
) -> DiscoveredAsset:
    """Build a column exactly as the Unity Catalog connector maps native types."""
    type_name = column.type_text.partition("(")[0]
    precision = scale = None
    if type_name == "DECIMAL":
        precision_text, scale_text = (
            column.type_text.removeprefix("DECIMAL(").removesuffix(")").split(",")
        )
        precision, scale = int(precision_text), int(scale_text)
    return column_asset(
        SOURCE_CODE,
        CATALOG_NAME,
        schema_name,
        table_name,
        ColumnInfo(
            name=column.name,
            type_name=type_name,
            type_text=column.type_text,
            nullable=column.nullable,
            type_precision=precision,
            type_scale=scale,
            position=position,
        ),
        include_relationships=True,
    )


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep the demo hierarchy and default metamodel inside a rolled-back transaction."""
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            # These storage checks include retained demo metadata without publishing it to discovery.
            from scripts.seed_dap_technical_assets import retained_inventory

            with retained_inventory(session):
                yield session
        finally:
            transaction.rollback()


def test_offline_imports_preserve_the_discovery_boundary(db: Session) -> None:
    """Metadata and lineage reruns preserve retained identities without silently admitting catalogs."""
    from scripts.seed_unity_catalog_demo_lineage import seed as seed_lineage

    # A separate caller has the ordinary discovery filter, independently of storage inspection fixtures.
    with Session(
        bind=db.get_bind(), join_transaction_mode="create_savepoint"
    ) as imports:
        assert seed(imports).assets == 353
        first = seed_lineage(imports)
        assert first.relationships > 0
        assert seed(imports).assets == 0
        repeat = seed_lineage(imports)
        assert repeat.relationships == 0
        assert repeat.existing_relationships == first.relationships
        assert not imports.info.get("include_excluded_assets")
        assert list(imports.scalars(select(Asset))) == []
        assert list(imports.scalars(select(AssetRelationship))) == []
        assert (
            len(
                list(
                    imports.scalars(
                        select(Asset).execution_options(include_excluded_assets=True)
                    )
                )
            )
            == 353
        )


@pytest.fixture
def domain_owner(db: Session) -> int:
    """Explicit demo Domains retain the same required accountability as ordinary catalogue Domains."""
    with db.begin():
        owner = User(
            username="demo-domain-owner",
            email="owner@example.test",
            password="not-a-login",
        )
        db.add(owner)
        db.flush()
        return owner.id


@pytest.mark.parametrize("retained", [False, True])
def test_explicit_demo_domain_admits_fresh_and_retained_metadata(
    db: Session, domain_owner: int, retained: bool
) -> None:
    """The complete demo opts into Customer ownership without changing standalone import defaults."""
    with Session(
        bind=db.get_bind(), join_transaction_mode="create_savepoint"
    ) as imports:
        if retained:
            seed(imports)
        with imports.begin():
            imports.add(
                Domain(
                    name="Customer",
                    description="Customer analytics ownership",
                    functional_owner_id=domain_owner,
                )
            )
        seed(imports, data_domain_name="Customer")
        assert len(list(imports.scalars(select(Asset)))) == 353
        imports.commit()
        assert seed(imports, data_domain_name="Customer").assets == 0
        assert not imports.info.get("include_excluded_assets")


def test_explicit_demo_domain_preserves_existing_different_ownership(
    db: Session,
    domain_owner: int,
) -> None:
    """A complete-demo rerun cannot silently move an already assigned connection to Customer."""
    with Session(
        bind=db.get_bind(), join_transaction_mode="create_savepoint"
    ) as imports:
        with imports.begin():
            imports.add_all(
                [
                    Domain(
                        name="Customer",
                        description="Customer analytics ownership",
                        functional_owner_id=domain_owner,
                    ),
                    Domain(
                        name="Finance",
                        description="Existing finance ownership",
                        functional_owner_id=domain_owner,
                    ),
                ]
            )
        seed(imports, data_domain_name="Finance")
        with pytest.raises(RuntimeError, match="another Data Domain"):
            seed(imports, data_domain_name="Customer")
        source = imports.scalar(
            select(SourceSystem).where(SourceSystem.code == SOURCE_CODE)
        )
        finance = imports.scalar(select(Domain).where(Domain.name == "Finance"))
        assert source is not None and finance is not None
        assert source.data_domain_id == finance.id


def test_seed_creates_connector_aligned_hierarchy_and_is_idempotent(
    db: Session,
) -> None:
    seed(db)
    source = db.scalar(select(SourceSystem).where(SourceSystem.code == SOURCE_CODE))
    assert source is not None
    assert source.name == SOURCE_NAME
    assert source.source_type == SOURCE_TYPE
    assert source.description == (
        "Customer and marketing analytics platform containing CRM data organized "
        "using a medallion architecture."
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystemConnection)
            .where(SourceSystemConnection.source_system_id == source.id)
        )
        == 0
    )

    assets = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    assets_by_name = {asset.external_qualified_name: asset for asset in assets}
    expected_names = {
        catalog_asset(SOURCE_CODE, {"name": CATALOG_NAME}).external_qualified_name
    }
    for schema in SCHEMAS:
        expected_names.add(
            schema_asset(
                SOURCE_CODE,
                CATALOG_NAME,
                {"name": schema.name},
                include_relationships=True,
            ).external_qualified_name
        )
        for table in schema.tables:
            expected_names.add(
                table_asset(
                    SOURCE_CODE,
                    CATALOG_NAME,
                    schema.name,
                    {"name": table.name, "table_type": "MANAGED"},
                    include_relationships=True,
                ).external_qualified_name
            )
            expected_names.update(
                _mapped_column_asset(
                    schema.name, table.name, column, position
                ).external_qualified_name
                for position, column in enumerate(table.columns, start=1)
            )

    assert set(assets_by_name) == expected_names
    assert len(assets_by_name) == len(expected_names)
    catalog_name = qualified_name(SOURCE_CODE, CATALOG_NAME)
    catalog = assets_by_name[catalog_name]
    assert catalog.asset_type.code == "catalog"
    assert catalog.description is not None
    assert catalog.description.startswith("Customer analytics catalog")
    assert (
        catalog.external_id
        == catalog_asset(SOURCE_CODE, {"name": CATALOG_NAME}).external_id
    )

    assert len(BRONZE.tables) == 7
    assert len(SILVER.tables) == 9
    assert len(GOLD.tables) == 9
    assert len([asset for asset in assets if asset.asset_type.code == "catalog"]) == 1
    assert len([asset for asset in assets if asset.asset_type.code == "schema"]) == 3

    for schema in SCHEMAS:
        schema_asset_record = assets_by_name[
            qualified_name(SOURCE_CODE, CATALOG_NAME, schema.name)
        ]
        assert schema_asset_record.description == schema.description
        assert (
            schema_asset_record.external_id
            == schema_asset(
                SOURCE_CODE,
                CATALOG_NAME,
                {"name": schema.name},
                include_relationships=True,
            ).external_id
        )
        for table in schema.tables:
            table_record = assets_by_name[
                qualified_name(SOURCE_CODE, CATALOG_NAME, schema.name, table.name)
            ]
            assert table_record.description == description(
                schema.name, table.name, None, table.description
            )
            assert table_record.metadata_json == {"table_type": "MANAGED"}
            assert (
                table_record.external_id
                == table_asset(
                    SOURCE_CODE,
                    CATALOG_NAME,
                    schema.name,
                    {"name": table.name, "table_type": "MANAGED"},
                    include_relationships=True,
                ).external_id
            )
            table_qualified_name = table_record.external_qualified_name
            assert table_qualified_name is not None
            assert len(
                [
                    item
                    for item in assets
                    if item.external_qualified_name is not None
                    and item.external_qualified_name.startswith(
                        table_qualified_name + "/"
                    )
                ]
            ) == len(table.columns)

    customer_id = assets_by_name[
        qualified_name(
            SOURCE_CODE, CATALOG_NAME, BRONZE.name, "customers", "customer_id"
        )
    ]
    customer_id_attributes = {
        item.attribute_type.code: item.value
        for item in build_attributes(customer_id, db).items
    }
    assert (
        customer_id.external_id
        == _mapped_column_asset(
            BRONZE.name, "customers", BRONZE.tables[0].columns[0], 1
        ).external_id
    )
    assert customer_id_attributes == {
        "data_type": "BIGINT",
        "native_type": "BIGINT",
        "nullable": False,
        "precision": None,
        "scale": None,
    }
    assert customer_id.metadata_json == {"position": 1}

    estimated_value = assets_by_name[
        qualified_name(
            SOURCE_CODE,
            CATALOG_NAME,
            BRONZE.name,
            "opportunities",
            "estimated_value",
        )
    ]
    estimated_value_attributes = {
        item.attribute_type.code: item.value
        for item in build_attributes(estimated_value, db).items
    }
    assert estimated_value_attributes == {
        "data_type": "DECIMAL",
        "native_type": "DECIMAL(18,2)",
        "nullable": True,
        "precision": 18,
        "scale": 2,
    }
    assert estimated_value.metadata_json == {"position": 9}

    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    relationships = list(
        db.scalars(
            select(AssetRelationship).where(
                AssetRelationship.source_asset_id.in_([asset.id for asset in assets])
            )
        )
    )
    assert len(relationships) == len(assets) - 1
    assert {relationship.relationship_type_id for relationship in relationships} == {
        contains.id
    }

    # Finish inspecting the first result so the repeat seed owns a fresh transaction.
    db.commit()
    second = seed(db)
    assert second.source_systems == 0
    assert second.assets == 0
    assert second.relationships == 0
    assert db.scalar(
        select(func.count())
        .select_from(Asset)
        .where(Asset.source_system_id == source.id)
    ) == len(expected_names)
    assert (
        db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(
                AssetRelationship.relationship_type_id == contains.id,
                AssetRelationship.source_asset_id.in_([asset.id for asset in assets]),
            )
        )
        == len(expected_names) - 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(AssetType)
            .where(AssetType.code.in_(("catalog", "schema", "table", "column")))
        )
        == 4
    )


def test_description_backfill_preserves_curated_metadata_and_associations(db: Session):
    # Existing seed identities and relationships remain stable when previously blank column descriptions are filled.
    with db.begin():
        seed_default_metamodel(db.connection())
        column_type_id = db.scalar(
            select(AssetType.id).where(AssetType.code == "column")
        )
        assert column_type_id is not None
        unrelated = Asset(
            name="Unrelated manual column",
            asset_type_id=column_type_id,
            description="Keep this unrelated column's meaning.",
        )
        db.add(unrelated)
    first = seed(db)
    assert first.descriptions_filled == 353
    assets = list(db.scalars(select(Asset)))
    source_id = db.scalar(
        select(SourceSystem.id).where(SourceSystem.code == SOURCE_CODE)
    )
    assert source_id is not None
    column = next(
        asset
        for asset in assets
        if asset.source_system_id == source_id and asset.asset_type.code == "column"
    )
    curated = next(
        asset
        for asset in assets
        if asset.source_system_id == source_id and asset.asset_type.code == "table"
    )
    column.description = "   "
    curated.description = (
        "Steward-owned business meaning that must survive future seed runs."
    )
    curated.metadata_json = {
        **(curated.metadata_json or {}),
        "curator_note": "Keep this unrelated metadata",
    }
    db.commit()
    before = {asset.id for asset in assets}
    count = db.scalar(select(func.count()).select_from(AssetRelationship))
    db.commit()
    second = seed(db)
    assert (
        second.assets == 0
        and second.descriptions_filled == 1
        and second.descriptions_preserved == 352
    )
    assert column.description and column.description.strip()
    assert (
        curated.description
        == "Steward-owned business meaning that must survive future seed runs."
    )
    preserved_metadata = curated.metadata_json
    assert preserved_metadata is not None
    assert preserved_metadata["curator_note"] == "Keep this unrelated metadata"
    assert unrelated.description == "Keep this unrelated column's meaning."
    assert {asset.id for asset in db.scalars(select(Asset))} == before
    assert db.scalar(select(func.count()).select_from(AssetRelationship)) == count
    db.rollback()
    third = seed(db)
    assert third.descriptions_filled == 0 and third.descriptions_preserved == 353


def test_verified_remote_comments_fill_missing_local_meaning_without_overwriting_curators(
    db: Session,
):
    # Connected source comments take precedence over canned text on first fill; later local curation remains protected.
    identity = qualified_name(
        SOURCE_CODE, CATALOG_NAME, BRONZE.name, "customers", "customer_id"
    )
    authoritative = (
        "CRM steward description verified on the configured demo Unity Catalog."
    )
    seeded = seed(db, source_descriptions={identity: authoritative})
    assert seeded.source_comment_conflicts == 0
    asset = db.scalar(select(Asset).where(Asset.external_qualified_name == identity))
    assert asset is not None and asset.description == authoritative
    asset.description = (
        "Locally curated explanation that must be reviewed rather than overwritten."
    )
    db.commit()
    again = seed(db, source_descriptions={identity: authoritative})
    assert again.descriptions_filled == 0
    assert again.source_comment_conflicts == 1
    assert (
        asset.description
        == "Locally curated explanation that must be reviewed rather than overwritten."
    )
