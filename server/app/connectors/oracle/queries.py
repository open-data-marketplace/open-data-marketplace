"""Accessible Oracle dictionary queries; never business data, DBA views or generated sequences."""

CONTEXT = "SELECT SYS_CONTEXT('USERENV','DB_NAME') AS database_name, SYS_CONTEXT('USERENV','CON_NAME') AS pdb_name, SYS_CONTEXT('USERENV','SERVICE_NAME') AS reported_service FROM dual"
OWNERS = """SELECT u.username AS name,u.user_id AS oid,u.created AS creation
 FROM all_users u WHERE u.oracle_maintained='N'
 ORDER BY u.username"""
RELATIONS = """SELECT o.object_name AS name,o.object_id AS oid,o.created AS creation,o.object_type AS kind,
 c.comments AS description FROM all_objects o
 LEFT JOIN all_mviews m ON m.owner=o.owner AND m.mview_name=o.object_name
 LEFT JOIN all_tables t ON t.owner=o.owner AND t.table_name=o.object_name
 LEFT JOIN all_tab_comments c ON c.owner=o.owner AND c.table_name=o.object_name
 WHERE o.owner=:owner AND o.subobject_name IS NULL AND o.generated='N' AND o.secondary='N'
 AND (o.object_type='VIEW' OR o.object_type='MATERIALIZED VIEW'
 OR (o.object_type='TABLE' AND m.mview_name IS NULL AND NOT EXISTS (SELECT 1 FROM all_objects mv WHERE mv.owner=o.owner AND mv.object_name=o.object_name AND mv.object_type='MATERIALIZED VIEW' AND mv.subobject_name IS NULL) AND t.dropped='NO' AND t.nested='NO' AND (t.iot_type IS NULL OR t.iot_type='IOT')))
 ORDER BY o.object_id"""
# Derive the count from the same visible relation inventory used for scanning.
RELATION_COUNTS = (
    "SELECT kind, COUNT(*) AS total FROM ("
    + RELATIONS.rsplit(" ORDER BY ", 1)[0]
    + ") GROUP BY kind"
)
COLUMNS = """SELECT c.column_name AS name,c.column_id AS position,c.internal_column_id AS internal_id,
 c.data_type,c.data_type_owner,c.data_length,c.data_precision,c.data_scale,c.char_length,c.char_used,
 c.nullable,c.data_default,c.identity_column,c.virtual_column,c.default_on_null,
 co.comments AS description FROM all_tab_cols c
 LEFT JOIN all_col_comments co ON co.owner=c.owner AND co.table_name=c.table_name AND co.column_name=c.column_name
 WHERE c.owner=:owner AND c.table_name=:name AND c.hidden_column='NO' AND c.user_generated='YES'
 ORDER BY c.column_id"""
IDENTITIES = """SELECT column_name,generation_type,identity_options FROM all_tab_identity_cols
 WHERE owner=:owner AND table_name=:name"""
CONSTRAINTS = """SELECT c.owner,c.constraint_name,c.constraint_type,c.status,c.validated,c.deferrable,c.deferred,c.delete_rule,
 cc.column_name,cc.position,rc.owner AS target_owner,rc.table_name AS target_table,rcc.column_name AS target_column
 FROM all_constraints c LEFT JOIN all_cons_columns cc ON cc.owner=c.owner AND cc.constraint_name=c.constraint_name
 LEFT JOIN all_constraints rc ON rc.owner=c.r_owner AND rc.constraint_name=c.r_constraint_name
 LEFT JOIN all_cons_columns rcc ON rcc.owner=rc.owner AND rcc.constraint_name=rc.constraint_name AND rcc.position=cc.position
 WHERE c.owner=:owner AND c.table_name=:name AND c.constraint_type IN ('P','U','R')
 ORDER BY c.constraint_name,cc.position"""
INDEXES = """SELECT i.owner,i.index_name,i.index_type,i.uniqueness,i.status,
 c.column_name,c.column_position,c.descend FROM all_indexes i
 JOIN all_ind_columns c ON c.index_owner=i.owner AND c.index_name=i.index_name
 WHERE i.table_owner=:owner AND i.table_name=:name ORDER BY i.owner,i.index_name,c.column_position"""
CURRENT = "SELECT object_name AS name,object_id AS oid,created AS creation FROM all_objects WHERE owner=:owner AND object_name=:name AND object_type=:kind AND subobject_name IS NULL"
VIEW_DEFINITION = (
    "SELECT text AS definition FROM all_views WHERE owner=:owner AND view_name=:name"
)
MVIEW_DEFINITION = (
    "SELECT query AS definition FROM all_mviews WHERE owner=:owner AND mview_name=:name"
)
