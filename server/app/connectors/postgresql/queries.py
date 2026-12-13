"""Bound, read-only pg_catalog statements; source names are always bound parameters."""

from typing import LiteralString, cast

from app.connectors.metadata_limits import MAX_METADATA_FIELD_BYTES


def bounded(expression: LiteralString, alias: LiteralString) -> LiteralString:
    # An honest PostgreSQL source must reject oversized free text before transferring it to the worker.
    return cast(
        LiteralString,
        f"CASE WHEN octet_length({expression}) <= {MAX_METADATA_FIELD_BYTES} "
        f"THEN {expression} END AS {alias}",
    )


def oversized(*expressions: LiteralString) -> LiteralString:
    # Distinguish genuine SQL NULL from withheld oversized text so incomplete metadata never certifies removal.
    return cast(
        LiteralString,
        (
            " OR ".join(
                f"COALESCE(octet_length({expression}) > {MAX_METADATA_FIELD_BYTES}, false)"
                for expression in expressions
            )
            + " AS __metadata_oversized"
        ),
    )


DATABASE: LiteralString = f"""SELECT oid::bigint AS oid, datname AS name,
 {bounded("shobj_description(oid, 'pg_database')", "description")},
 {oversized("shobj_description(oid, 'pg_database')")}
 FROM pg_database WHERE datname=current_database()"""
SCHEMAS: LiteralString = f"""SELECT oid::bigint AS oid, nspname AS name,
 {bounded("obj_description(oid, 'pg_namespace')", "description")},
 {oversized("obj_description(oid, 'pg_namespace')")},
 has_schema_privilege(oid, 'USAGE') AS accessible
 FROM pg_namespace WHERE nspname <> 'information_schema' AND left(nspname,3) <> 'pg_'
 ORDER BY nspname"""
RELATIONS: LiteralString = f"""SELECT c.oid::bigint AS oid,c.relname AS name,c.relkind::text AS kind,
 c.relispartition AS is_partition,
 {bounded("obj_description(c.oid,'pg_class')", "description")},
 {oversized("obj_description(c.oid,'pg_class')")},
 has_table_privilege(c.oid,'SELECT') AS accessible
 FROM pg_class c WHERE c.relnamespace=%s AND c.relkind IN ('r','p','v','m') ORDER BY c.oid"""
# Count only the relation kinds enumerated by the scanner under the same source snapshot.
RELATION_COUNTS = """SELECT c.relkind::text AS kind, COUNT(*) AS total FROM pg_class c
 WHERE c.relnamespace=ANY(%s::oid[]) AND c.relkind IN ('r','p','v','m') GROUP BY c.relkind"""
COLUMNS: LiteralString = f"""SELECT a.attnum::int AS position,a.attname AS name,
 format_type(a.atttypid,a.atttypmod) AS native_type,format_type(a.atttypid,NULL) AS data_type,t.typname AS provider_type_name,
 NOT a.attnotnull AS nullable,
 {bounded("pg_get_expr(d.adbin,d.adrelid)", "default_expression")},
 a.attidentity::text AS identity_generation,a.attgenerated::text AS generated,
 {bounded("col_description(a.attrelid,a.attnum)", "description")},
 {oversized("pg_get_expr(d.adbin,d.adrelid)", "col_description(a.attrelid,a.attnum)")}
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
DEFINITION: LiteralString = f"""SELECT {bounded("definition", "definition")}, {oversized("definition")}
 FROM (SELECT pg_get_viewdef(%s::oid, true) AS definition) AS view_metadata"""
