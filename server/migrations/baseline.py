"""Frozen PostgreSQL baseline execution and empty-installation safety rules."""

import sqlalchemy as sa
from alembic import op

REFERENCE_TABLES = frozenset(
    {
        "agent_generation_capacity",
        "asset_type",
        "asset_attribute_type",
        "asset_relationship_type",
        "asset_relationship_type_constraint",
        "branding_profile",
        "classifications",
        "strategic_driver",
    }
)

# Stored generated values are not populated in PostgreSQL BEFORE row triggers.
GENERATED_COLUMNS = {
    "asset": ("identity_qualified_name",),
    "audit_record_subject": ("primary_audit_record_id",),
    "business_term_relationship": ("active_marker",),
    "critical_data_elements": ("scope_key",),
    "data_issue_subject": ("primary_issue_id",),
    "data_quality_assessment": ("current_asset_id",),
    "data_quality_check": ("external_instance_key",),
    "data_quality_execution": ("external_instance_key",),
    "data_quality_result": ("current_check_id",),
    "semantic_model_registry": ("active_slot",),
}


def execute(statement: str) -> None:
    """Keep SQL function bodies literal, including percent signs and bind-like text."""
    op.execute(sa.DDL(statement.replace("%", "%%")))


def require_new_catalogue() -> None:
    """Only create a PostgreSQL 16+ catalogue in an empty, explicitly selected schema."""
    if op.get_context().as_sql:
        return
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        raise RuntimeError("The baseline requires PostgreSQL 16 or newer")
    version = connection.dialect.server_version_info
    if version is None or version < (16,):
        raise RuntimeError("The baseline requires PostgreSQL 16 or newer")
    if connection.scalar(sa.text("SHOW server_encoding")) != "UTF8":
        raise RuntimeError("The baseline requires a UTF8 PostgreSQL database")
    schema = connection.scalar(sa.text("SELECT current_schema()"))
    if not isinstance(schema, str):
        raise RuntimeError("The baseline requires a writable current schema")
    inspector = sa.inspect(connection)
    if (
        set(inspector.get_table_names(schema=schema)) - {"alembic_version"}
        or inspector.get_view_names(schema=schema)
        or inspector.get_materialized_view_names(schema=schema)
    ):
        raise RuntimeError(
            "The baseline requires an empty schema. Existing MySQL installations "
            "cannot adopt this PostgreSQL baseline by stamping or copying data."
        )


def require_empty_business_data() -> None:
    """Never remove catalogue protections while retained business evidence exists."""
    if op.get_context().as_sql:
        raise RuntimeError(
            "Baseline downgrades require an online empty-catalogue check"
        )
    connection = op.get_bind()
    quote = connection.dialect.identifier_preparer.quote_identifier
    schema = connection.scalar(sa.text("SELECT current_schema()"))
    if not isinstance(schema, str):
        raise RuntimeError("The baseline requires a writable current schema")
    for name in sorted(
        set(sa.inspect(connection).get_table_names(schema=schema))
        - REFERENCE_TABLES
        - {"alembic_version"}
    ):
        query = f"SELECT 1 FROM {quote(schema)}.{quote(name)}"
        # The shipped experience singleton is safe to remove only at installation defaults.
        if name == "application_feature_scope":
            query += """ WHERE NOT (
                catalogue_foundation_enabled AND quality_remediation_enabled
                AND business_logical_modelling_enabled AND delivery_consumption_enabled
                AND glossary_business_terms_enabled
            )"""
        if connection.scalar(sa.text(f"{query} LIMIT 1")) is not None:
            raise RuntimeError(
                f"Cannot downgrade the baseline while {name} contains business "
                "data. Retain the installation and restore a verified backup "
                "instead of removing its schema or protections."
            )


def install_foundations() -> None:
    """Install schema-local comparison/search contracts before creating domain tables."""
    # Online migrations already establish UTC in env.py; exported SQL needs its own transaction setting.
    if op.get_context().as_sql:
        execute("SET LOCAL TIME ZONE 'UTC'")
    execute("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
    execute(
        """DO $keyword_extension$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_extension e JOIN pg_namespace n
                ON n.oid=e.extnamespace
                WHERE e.extname='pg_trgm' AND n.nspname <> 'public'
            ) THEN
                RAISE EXCEPTION 'Keyword candidate indexes require pg_trgm in public. Have the migration operator review existing extension placement; do not relocate shared extension objects automatically.';
            END IF;
        END
        $keyword_extension$"""
    )
    execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
    execute(
        "CREATE COLLATION marketplace_ai_ci "
        "(provider = icu, locale = 'und-u-ks-level1', deterministic = false)"
    )
    execute(
        "CREATE COLLATION marketplace_as_ci "
        "(provider = icu, locale = 'und-u-ks-level2', deterministic = false)"
    )
    execute(
        """CREATE FUNCTION marketplace_search_key(input text)
        RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
        RETURN lower(public.unaccent('public.unaccent'::regdictionary, input)
            COLLATE marketplace_ai_ci) COLLATE "C" """
    )
    execute(
        """CREATE FUNCTION marketplace_json_length(input jsonb)
        RETURNS integer LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
        RETURN CASE jsonb_typeof(input)
            WHEN 'array' THEN jsonb_array_length(input)
            WHEN 'object' THEN (SELECT count(*)::integer FROM jsonb_object_keys(input))
            ELSE 1 END"""
    )
    execute(
        """CREATE FUNCTION marketplace_touch_updated_at()
        RETURNS trigger LANGUAGE plpgsql AS $body$
        BEGIN
            IF current_setting('marketplace.preserve_updated_at', true) IS DISTINCT FROM 'on'
                AND NEW.updated_at IS NOT DISTINCT FROM OLD.updated_at
                AND (to_jsonb(NEW) - COALESCE(TG_ARGV, ARRAY[]::text[]))
                    IS DISTINCT FROM
                    (to_jsonb(OLD) - COALESCE(TG_ARGV, ARRAY[]::text[])) THEN
                NEW.updated_at := timezone('UTC', statement_timestamp());
            END IF;
            RETURN NEW;
        END
        $body$"""
    )


def install_timestamp_trigger(table: str) -> None:
    """Raw SQL writers receive the same last-modified behavior as ORM writers."""
    arguments = ", ".join(f"'{column}'" for column in GENERATED_COLUMNS.get(table, ()))
    execute(
        f'CREATE TRIGGER zzz_touch_updated_at BEFORE UPDATE ON "{table}" '
        f"FOR EACH ROW EXECUTE FUNCTION marketplace_touch_updated_at({arguments})"
    )


def remove_foundations() -> None:
    """Leave shared trusted extensions installed for other schemas using the database."""
    execute("DROP FUNCTION marketplace_touch_updated_at()")
    execute("DROP FUNCTION marketplace_json_length(jsonb)")
    execute("DROP FUNCTION marketplace_search_key(text)")
    execute("DROP COLLATION marketplace_as_ci")
    execute("DROP COLLATION marketplace_ai_ci")
