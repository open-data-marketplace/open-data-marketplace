"""Install only the required technical metamodel and reference catalogue."""

from migrations.baseline import REFERENCE_TABLES, execute, require_empty_business_data

revision = "pg_0005_reference_data"
down_revision = "pg_0004_database_protections"
branch_labels = None
depends_on = None

# These are installation constants, never demo users or curated business data.
STATEMENTS = (
    r"""INSERT INTO "agent_generation_capacity" ("id") VALUES (1)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (1, 'system', 'System', 'A technical platform or application that provides or manages data.', NULL, true, true, 1)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (2, 'database', 'Database', 'A logical or physical database containing structured data objects.', NULL, true, true, 2)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (3, 'catalog', 'Catalog', 'A metadata namespace containing schemas and other technical data objects.', NULL, true, true, 3)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (4, 'schema', 'Schema', 'A logical namespace used to organize technical data objects such as tables and views.', NULL, true, true, 4)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (5, 'table', 'Table', 'A structured collection of data stored in rows and columns.', NULL, true, true, 5)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (6, 'view', 'View', 'A virtual data object derived from one or more underlying data objects.', NULL, true, true, 6)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (7, 'column', 'Column', 'An individual data field within a table, view or comparable structured data object.', NULL, true, true, 7)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (8, 'file', 'File', 'A technical data object representing data stored as a file.', NULL, true, true, 8)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (9, 'dashboard', 'Dashboard', 'An interactive visualization used to present metrics, insights and analytical information.', NULL, true, true, 9)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (10, 'report', 'Report', 'A structured presentation of data or analytical information.', NULL, true, true, 10)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (11, 'api', 'API', 'A technical interface through which data or functionality can be accessed programmatically.', NULL, true, true, 11)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (12, 'ai_model', 'AI Model', 'A technical model used to perform machine learning or artificial intelligence tasks.', NULL, true, true, 12)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (13, 'collection', 'Collection', 'A document-store dataset containing documents, not relational rows.', NULL, true, true, 13)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (14, 'field', 'Field', 'A declared or observed document property identified by a canonical structured path.', NULL, true, true, 14)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (15, 'volume', 'Volume', 'A storage container in a catalog schema for files and directories.', NULL, true, true, 15)""",
    r"""INSERT INTO "asset_type" ("id", "code", "name", "description", "icon", "is_active", "is_system_default", "sort_order") VALUES (16, 'directory', 'Directory', 'A folder in a volume that can hold files and subdirectories.', NULL, true, true, 16)""",
    r"""INSERT INTO "asset_relationship_type" ("id", "code", "name", "description", "allow_self", "is_active", "is_system_default") VALUES (1, 'contains', 'Contains', 'Indicates that one technical Asset logically contains another technical Asset.', false, true, true)""",
    r"""INSERT INTO "asset_relationship_type" ("id", "code", "name", "description", "allow_self", "is_active", "is_system_default") VALUES (2, 'data_flow', 'Data Flow', 'Indicates that data in the source technical asset contributes to or is used to derive data in the target technical asset.', false, true, true)""",
    r"""INSERT INTO "asset_relationship_type" ("id", "code", "name", "description", "allow_self", "is_active", "is_system_default") VALUES (3, 'field_parent', 'Parent field', 'Declared or observed nested field structure; not a foreign key or lineage edge', false, true, true)""",
    r"""INSERT INTO "asset_relationship_type" ("id", "code", "name", "description", "allow_self", "is_active", "is_system_default") VALUES (4, 'foreign_key', 'Foreign key', 'Provider-reported referential constraint from the referencing table to the referenced table', true, true, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (1, 7, 'data_type', 'Data Type', 'Logical data type of the column.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (2, 7, 'native_type', 'Native Type', 'Data type as declared by the source platform.', 'text', false, false, NULL, 2, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (3, 7, 'nullable', 'Nullable', 'Whether the column accepts nulls.', 'boolean', false, false, NULL, 3, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (4, 7, 'precision', 'Precision', 'Numeric precision.', 'integer', false, false, NULL, 4, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (5, 7, 'scale', 'Scale', 'Numeric scale.', 'integer', false, false, NULL, 5, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (6, 5, 'table_type', 'Table Type', 'Kind of table, such as managed or external.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (7, 5, 'row_count', 'Row Count', 'Number of rows in the table.', 'integer', false, false, NULL, 2, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (8, 6, 'view_type', 'View Type', 'Kind of view, such as standard or materialized.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (9, 8, 'file_format', 'File Format', 'Format of the file, such as csv or parquet.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (10, 8, 'file_size', 'File Size', 'Size of the file in bytes.', 'integer', false, false, NULL, 2, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (11, 11, 'protocol', 'Protocol', 'Access protocol, such as REST or GraphQL.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (12, 12, 'model_type', 'Model Type', 'Kind of model, such as classification.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (13, 14, 'data_type', 'BSON types', 'Declared and observed BSON type names; mixed types remain distinct.', 'string', false, false, NULL, 1, true)""",
    r"""INSERT INTO "asset_attribute_type" ("id", "asset_type_id", "code", "name", "description", "data_type", "is_required", "is_multi_value", "default_value", "sort_order", "is_active") VALUES (14, 14, 'native_type', 'Native BSON types', 'Provider BSON types, not inferred SQL types.', 'string', false, false, NULL, 2, true)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (1, 1, 1, 2)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (2, 1, 1, 3)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (3, 1, 2, 4)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (4, 1, 2, 5)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (5, 1, 2, 6)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (6, 1, 3, 4)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (7, 1, 4, 5)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (8, 1, 4, 6)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (9, 1, 5, 7)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (10, 1, 6, 7)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (11, 1, 1, 8)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (12, 1, 1, 9)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (13, 1, 1, 10)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (14, 1, 1, 11)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (15, 1, 1, 12)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (16, 1, 2, 13)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (17, 1, 13, 14)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (18, 1, 6, 14)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (19, 2, 5, 5)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (20, 2, 5, 6)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (21, 2, 6, 5)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (22, 2, 6, 6)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (23, 2, 7, 7)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (24, 2, 13, 13)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (25, 2, 13, 6)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (26, 2, 6, 13)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (27, 3, 14, 14)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (28, 4, 5, 5)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (29, 1, 16, 8)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (30, 1, 15, 8)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (31, 1, 4, 15)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (32, 1, 16, 16)""",
    r"""INSERT INTO "asset_relationship_type_constraint" ("id", "relationship_type_id", "source_asset_type_id", "target_asset_type_id") VALUES (33, 1, 15, 16)""",
    r"""INSERT INTO "classifications" ("id", "code", "name", "rank", "description") VALUES (1, 'PUBLIC', 'Public', 1, 'Information suitable for public disclosure.')""",
    r"""INSERT INTO "classifications" ("id", "code", "name", "rank", "description") VALUES (2, 'INTERNAL', 'Internal', 2, 'Information intended for internal use.')""",
    r"""INSERT INTO "classifications" ("id", "code", "name", "rank", "description") VALUES (3, 'CONFIDENTIAL', 'Confidential', 3, 'Information restricted to authorized recipients.')""",
    r"""INSERT INTO "classifications" ("id", "code", "name", "rank", "description") VALUES (4, 'HIGHLY_CONFIDENTIAL', 'Highly Confidential', 4, 'Information requiring the most restrictive confidentiality handling.')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (1, 'regulatory_compliance', 'Regulatory & Compliance')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (2, 'operational_resilience', 'Operational Resilience')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (3, 'financial_performance', 'Financial Performance')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (4, 'customer_experience', 'Customer Experience')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (5, 'risk_management', 'Risk Management')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (6, 'strategic_transformation', 'Strategic Transformation')""",
    r"""INSERT INTO "strategic_driver" ("id", "code", "name") VALUES (7, 'competitive_advantage', 'Competitive Advantage')""",
    r"""INSERT INTO "application_feature_scope" ("id") VALUES (1)""",
    r"""INSERT INTO "branding_profile" ("id", "values", "revision", "updated_by") VALUES (1, '{}', 0, NULL)""",
)


def upgrade() -> None:
    # Explicit reference identities remain stable across clean installations.
    for statement in STATEMENTS:
        execute(statement)
    # Keep generated identities ahead of the explicit installation rows.
    for table in sorted(REFERENCE_TABLES):
        execute(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f'(SELECT max(id) FROM "{table}"))'
        )


def downgrade() -> None:
    # Reference rows cannot be removed underneath retained business evidence.
    require_empty_business_data()
    for table in (
        "branding_profile",
        "application_feature_scope",
        "strategic_driver",
        "classifications",
        "asset_relationship_type_constraint",
        "asset_attribute_type",
        "asset_relationship_type",
        "asset_type",
        "agent_generation_capacity",
    ):
        execute(f'DELETE FROM "{table}"')
