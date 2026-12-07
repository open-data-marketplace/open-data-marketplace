"""Compare PostgreSQL catalogue structure without reading or changing application data."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from sqlalchemy import Connection, create_engine, text

from app.core.config import DATABASE_URL

SchemaSnapshot = dict[str, dict[str, str]]


def normalize_definition(definition: str, schema: str) -> str:
    """Make independent schema names comparable while retaining shared extension references."""
    identifier = rf'(?:"{re.escape(schema)}"|{re.escape(schema)})'
    return re.sub(
        rf"(?<![\w\"]){identifier}\.(?!unaccent\b)",
        '"<schema>".',
        definition,
    )


def capture_schema(connection: Connection, schema: str | None = None) -> SchemaSnapshot:
    """Read structural PostgreSQL catalogues, excluding data and sequence positions."""
    if connection.dialect.name != "postgresql":
        raise ValueError("Schema comparison requires PostgreSQL connections")
    selected = schema or connection.scalar(text("SELECT current_schema()"))
    if not isinstance(selected, str) or not selected:
        raise ValueError("Select a schema before comparing catalogues")
    if not connection.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname=:schema)"),
        {"schema": selected},
    ):
        raise ValueError(f"Schema does not exist: {selected}")
    # PostgreSQL 17 renamed locale columns; retain the same comparison fields across supported servers.
    modern_locales = (connection.dialect.server_version_info or ()) >= (17,)
    database_locale = "datlocale" if modern_locales else "daticulocale"
    collation_locale = "colllocale" if modern_locales else "colliculocale"
    snapshot: SchemaSnapshot = {}
    queries = (
        (
            "database",
            f"""SELECT 'defaults' AS name, pg_encoding_to_char(encoding) AS encoding,
                datcollate AS collation, datctype AS character_type,
                datlocprovider AS locale_provider, {database_locale} AS icu_locale,
                datcollversion AS collation_version
            FROM pg_database WHERE datname=current_database()""",
        ),
        (
            "schema",
            """SELECT 'attributes' AS name, pg_get_userbyid(nspowner) AS owner,
                nspacl::text AS privileges FROM pg_namespace WHERE nspname=:schema""",
        ),
        (
            "extension",
            """SELECT e.extname AS name, e.extversion AS version, n.nspname AS schema,
                e.extrelocatable AS relocatable
            FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
            WHERE e.extname='unaccent' OR n.nspname=:schema""",
        ),
        (
            "relation",
            """SELECT c.relname AS name, c.relkind AS kind,
                pg_get_userbyid(c.relowner) AS owner, c.reloptions::text AS options,
                c.relpersistence AS persistence, c.relrowsecurity AS row_security,
                c.relforcerowsecurity AS force_row_security, c.relacl::text AS privileges,
                CASE WHEN c.relkind IN ('v','m') THEN pg_get_viewdef(c.oid, true) END AS view,
                CASE WHEN c.relkind='p' THEN pg_get_partkeydef(c.oid) END AS partition_key,
                pg_get_expr(c.relpartbound,c.oid) AS partition_bound
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=:schema AND c.relkind IN ('r','p','v','m','f')""",
        ),
        (
            "column",
            """SELECT c.relname || '.' || a.attname AS name, a.attnum AS position,
                format_type(a.atttypid,a.atttypmod) AS type, a.attnotnull AS not_null,
                a.attidentity AS identity, a.attgenerated AS generated,
                pg_get_expr(d.adbin,d.adrelid) AS default,
                CASE WHEN a.attcollation<>0
                    THEN quote_ident(cn.nspname)||'.'||quote_ident(co.collname) END AS collation
            FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
            LEFT JOIN pg_collation co ON co.oid=a.attcollation
            LEFT JOIN pg_namespace cn ON cn.oid=co.collnamespace
            WHERE n.nspname=:schema AND c.relkind IN ('r','p','v','m','f')
                AND a.attnum>0 AND NOT a.attisdropped""",
        ),
        (
            "constraint",
            """SELECT c.relname||'.'||co.conname AS name, co.contype AS type,
                pg_get_constraintdef(co.oid,true) AS definition,
                co.condeferrable AS deferrable, co.condeferred AS deferred,
                co.convalidated AS validated, co.connoinherit AS no_inherit
            FROM pg_constraint co JOIN pg_class c ON c.oid=co.conrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema""",
        ),
        (
            "index",
            """SELECT c.relname AS name, pg_get_indexdef(i.indexrelid) AS definition,
                i.indisvalid AS valid, i.indisready AS ready,
                i.indisreplident AS replica_identity, c.reloptions::text AS options,
                ts.spcname AS tablespace
            FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            LEFT JOIN pg_tablespace ts ON ts.oid=c.reltablespace
            WHERE n.nspname=:schema""",
        ),
        (
            "enum",
            """SELECT t.typname AS name,
                json_agg(e.enumlabel ORDER BY e.enumsortorder)::text AS labels
            FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
            JOIN pg_enum e ON e.enumtypid=t.oid WHERE n.nspname=:schema GROUP BY t.typname""",
        ),
        (
            "collation",
            f"""SELECT c.collname AS name, c.collprovider AS provider,
                c.collisdeterministic AS deterministic, c.collencoding AS encoding,
                c.collcollate AS collation, c.collctype AS character_type,
                c.{collation_locale} AS icu_locale, c.collversion AS version
            FROM pg_collation c JOIN pg_namespace n ON n.oid=c.collnamespace
            WHERE n.nspname=:schema""",
        ),
        (
            "function",
            """SELECT p.proname||'('||pg_get_function_identity_arguments(p.oid)||')' AS name,
                pg_get_functiondef(p.oid) AS definition,
                pg_get_userbyid(p.proowner) AS owner, p.proacl::text AS privileges
            FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname=:schema AND p.prokind IN ('f','p')""",
        ),
        (
            "trigger",
            """SELECT c.relname||'.'||t.tgname AS name,
                pg_get_triggerdef(t.oid,true) AS definition, t.tgenabled AS enabled
            FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=:schema AND NOT t.tgisinternal""",
        ),
        (
            "sequence",
            """SELECT c.relname AS name, format_type(s.seqtypid,NULL) AS type,
                s.seqstart AS start, s.seqincrement AS increment, s.seqmax AS maximum,
                s.seqmin AS minimum, s.seqcache AS cache, s.seqcycle AS cycle,
                pg_get_userbyid(c.relowner) AS owner, c.relacl::text AS privileges,
                tc.relname AS owned_table, a.attname AS owned_column, d.deptype AS dependency
            FROM pg_sequence s JOIN pg_class c ON c.oid=s.seqrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            LEFT JOIN pg_depend d ON d.objid=c.oid AND d.classid='pg_class'::regclass
                AND d.refclassid='pg_class'::regclass AND d.deptype IN ('a','i')
            LEFT JOIN pg_class tc ON tc.oid=d.refobjid
            LEFT JOIN pg_attribute a ON a.attrelid=tc.oid AND a.attnum=d.refobjsubid
            WHERE n.nspname=:schema""",
        ),
        (
            "policy",
            """SELECT c.relname||'.'||p.polname AS name, p.polcmd AS command,
                p.polpermissive AS permissive,
                ARRAY(SELECT pg_get_userbyid(roleid) FROM unnest(p.polroles) roleid
                    ORDER BY roleid)::text AS roles,
                pg_get_expr(p.polqual,p.polrelid) AS using_expression,
                pg_get_expr(p.polwithcheck,p.polrelid) AS check_expression
            FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema""",
        ),
        (
            "rule",
            """SELECT c.relname||'.'||r.rulename AS name,
                pg_get_ruledef(r.oid,true) AS definition, r.ev_enabled AS enabled
            FROM pg_rewrite r JOIN pg_class c ON c.oid=r.ev_class
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=:schema AND r.rulename<>'_RETURN'""",
        ),
        (
            "text_search_dictionary",
            """SELECT n.nspname||'.'||d.dictname AS name, d.dictinitoption AS options,
                tn.nspname||'.'||t.tmplname AS template
            FROM pg_ts_dict d JOIN pg_namespace n ON n.oid=d.dictnamespace
            JOIN pg_ts_template t ON t.oid=d.dicttemplate
            JOIN pg_namespace tn ON tn.oid=t.tmplnamespace
            WHERE n.nspname=:schema OR (n.nspname='public' AND d.dictname='unaccent')""",
        ),
    )
    # Roll back only capture's local settings and failed reads, preserving the caller's earlier work.
    with connection.begin_nested():
        # A stable search path makes pg_get_* render qualifications identically across schemas.
        prior_path = connection.scalar(text("SHOW search_path"))
        connection.execute(text("SELECT set_config('search_path','pg_catalog',true)"))
        for kind, query in queries:
            for row in connection.execute(text(query), {"schema": selected}).mappings():
                key = f"{kind}:{normalize_definition(str(row['name']), selected)}"
                snapshot[key] = {
                    field: normalize_definition(str(value), selected)
                    for field, value in row.items()
                    if field != "name"
                }
        # Restore successful captures explicitly; savepoint rollback restores failed captures automatically.
        connection.execute(
            text("SELECT set_config('search_path',:prior,true)"), {"prior": prior_path}
        )
    return snapshot


def compare_schemas(source: SchemaSnapshot, target: SchemaSnapshot) -> list[str]:
    """Report every missing, extra, or changed structural attribute."""
    differences: list[str] = []
    for name in sorted(source.keys() | target.keys()):
        if name not in target:
            differences.append(f"Missing target object: {name}")
        elif name not in source:
            differences.append(f"Unexpected target object: {name}")
        else:
            for field in sorted(source[name].keys() | target[name].keys()):
                if source[name].get(field) != target[name].get(field):
                    differences.append(f"Different definition: {name}.{field}")
    return differences


def main() -> int:
    """Compare independently selected databases/schemas using the configured account."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Reference PostgreSQL database")
    parser.add_argument(
        "--target", required=True, help="Comparison PostgreSQL database"
    )
    parser.add_argument("--source-schema", default="public")
    parser.add_argument("--target-schema", default="public")
    parser.add_argument("--report", type=Path, help="Write a JSON comparison summary")
    args = parser.parse_args()
    if (args.source, args.source_schema) == (args.target, args.target_schema):
        parser.error("Source and target must be different databases or schemas")
    snapshots: list[SchemaSnapshot] = []
    for name, schema in (
        (args.source, args.source_schema),
        (args.target, args.target_schema),
    ):
        engine = create_engine(DATABASE_URL.set(database=name))
        try:
            with engine.connect() as connection:
                snapshots.append(capture_schema(connection, schema))
        finally:
            engine.dispose()
    differences = compare_schemas(*snapshots)
    report = {
        "source": f"{args.source}.{args.source_schema}",
        "target": f"{args.target}.{args.target_schema}",
        "source_objects": dict(Counter(key.split(":")[0] for key in snapshots[0])),
        "target_objects": dict(Counter(key.split(":")[0] for key in snapshots[1])),
        "differences": differences,
        "excluded_operational_values": [
            "application data (including alembic_version row values)",
            "sequence current positions",
            "statistics and object OIDs",
        ],
    }
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
