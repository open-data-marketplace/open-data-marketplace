"""Bound, read-only pg_catalog statements; source names are always bound parameters."""

DATABASE = """SELECT oid::bigint AS oid, datname AS name,
 shobj_description(oid, 'pg_database') AS description FROM pg_database WHERE datname=current_database()"""
SCHEMAS = """SELECT oid::bigint AS oid, nspname AS name,
 obj_description(oid, 'pg_namespace') AS description,
 has_schema_privilege(oid, 'USAGE') AS accessible
 FROM pg_namespace WHERE nspname <> 'information_schema' AND left(nspname,3) <> 'pg_'
 ORDER BY nspname"""
RELATIONS = """SELECT c.oid::bigint AS oid,c.relname AS name,c.relkind::text AS kind,
 c.relispartition AS is_partition, obj_description(c.oid,'pg_class') AS description,
 has_table_privilege(c.oid,'SELECT') AS accessible
 FROM pg_class c WHERE c.relnamespace=%s AND c.relkind IN ('r','p','v','m') ORDER BY c.oid"""
# Count only the relation kinds enumerated by the scanner under the same source snapshot.
RELATION_COUNTS = """SELECT c.relkind::text AS kind, COUNT(*) AS total FROM pg_class c
 WHERE c.relnamespace=ANY(%s::oid[]) AND c.relkind IN ('r','p','v','m') GROUP BY c.relkind"""
COLUMNS = """SELECT a.attnum::int AS position,a.attname AS name,
 format_type(a.atttypid,a.atttypmod) AS native_type,format_type(a.atttypid,NULL) AS data_type,t.typname AS provider_type_name,
 NOT a.attnotnull AS nullable,pg_get_expr(d.adbin,d.adrelid) AS default_expression,
 a.attidentity::text AS identity_generation,a.attgenerated::text AS generated,
 col_description(a.attrelid,a.attnum) AS description
 FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid
 LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
 WHERE a.attrelid=%s AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum"""
KEYS = """SELECT k.oid::bigint AS oid,k.conname AS name,k.contype::text AS kind,
 k.conkey::int[] AS source_positions,k.confkey::int[] AS target_positions,
 nt.nspname AS target_schema,ct.relname AS target_table,
 ARRAY(SELECT attname::text FROM unnest(k.conkey) WITH ORDINALITY u(num,seq)
 JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=u.num ORDER BY seq) AS columns,
 ARRAY(SELECT attname::text FROM unnest(k.confkey) WITH ORDINALITY u(num,seq)
 JOIN pg_attribute a ON a.attrelid=k.confrelid AND a.attnum=u.num ORDER BY seq) AS target_columns,
 k.confupdtype::text AS update_action,k.confdeltype::text AS delete_action
 FROM pg_constraint k LEFT JOIN pg_class ct ON ct.oid=k.confrelid
 LEFT JOIN pg_namespace nt ON nt.oid=ct.relnamespace
 WHERE k.conrelid=%s AND k.contype IN ('p','f','u') ORDER BY k.oid"""
DEFINITION = "SELECT pg_get_viewdef(%s::oid, true) AS definition"
