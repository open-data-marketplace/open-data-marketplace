"""Metadata-only remote SQL. Filters use literals escaped by the Quack adapter."""

CONTEXT = (
    "SELECT 1 AS ok, version() AS server_version, current_database() AS remote_catalog"
)
CATALOGS = "SELECT database_name AS name, database_oid AS provider_oid, comment AS description FROM duckdb_databases() WHERE NOT internal AND database_name <> 'temp' ORDER BY database_name"
SCHEMAS = "SELECT schema_name AS name, oid AS provider_oid, comment AS description FROM duckdb_schemas() WHERE database_name={catalog} AND (NOT internal OR schema_name='main') AND schema_name NOT IN ('information_schema','pg_catalog') ORDER BY schema_name"
RELATIONS = """SELECT table_name AS name, table_oid AS provider_oid, comment AS description, 'table' AS kind
 FROM duckdb_tables() WHERE database_name={catalog} AND schema_name={schema} AND NOT internal AND NOT temporary
 UNION ALL SELECT view_name AS name, view_oid AS provider_oid, comment AS description, 'view' AS kind
 FROM duckdb_views() WHERE database_name={catalog} AND schema_name={schema} AND NOT internal AND NOT temporary
 ORDER BY kind,name"""
# Reuse the relation inventory predicates for the scan-wide work count.
RELATION_COUNTS = (
    "SELECT kind, COUNT(*) AS total FROM ("
    + RELATIONS.rsplit(" ORDER BY ", 1)[0]
    + ") GROUP BY kind"
)
COLUMNS = """SELECT column_name AS name,column_index AS position,comment AS description,column_default,
 is_nullable,data_type,data_type_id,numeric_precision,numeric_scale,character_maximum_length,is_generated,generation_expression
 FROM duckdb_columns() WHERE database_name={catalog} AND schema_name={schema} AND table_name={relation} AND NOT internal ORDER BY column_index"""
CONSTRAINTS = """SELECT constraint_name,constraint_type,constraint_column_names,expression,constraint_text
 FROM duckdb_constraints() WHERE database_name={catalog} AND schema_name={schema} AND table_name={relation} ORDER BY constraint_index"""
FOREIGN_KEYS = """SELECT rc.constraint_name,fk.column_name AS source_column,fk.ordinal_position,
 pk.table_catalog AS target_catalog,pk.table_schema AS target_schema,pk.table_name AS target_table,pk.column_name AS target_column,
 rc.update_rule,rc.delete_rule FROM information_schema.referential_constraints rc
 JOIN information_schema.key_column_usage fk ON fk.constraint_catalog=rc.constraint_catalog AND fk.constraint_schema=rc.constraint_schema AND fk.constraint_name=rc.constraint_name
 JOIN information_schema.key_column_usage pk ON pk.constraint_catalog=rc.unique_constraint_catalog AND pk.constraint_schema=rc.unique_constraint_schema AND pk.constraint_name=rc.unique_constraint_name AND pk.ordinal_position=coalesce(fk.position_in_unique_constraint,fk.ordinal_position)
 WHERE fk.table_catalog={catalog} AND fk.table_schema={schema} AND fk.table_name={relation}
 ORDER BY rc.constraint_name,fk.ordinal_position"""
INDEXES = """SELECT index_name,is_unique,is_primary,expressions,comment FROM duckdb_indexes()
 WHERE database_name={catalog} AND schema_name={schema} AND table_name={relation} ORDER BY index_name"""
DEFINITION = "SELECT sql AS definition FROM duckdb_views() WHERE database_name={catalog} AND schema_name={schema} AND view_name={relation} AND NOT internal AND NOT temporary"
