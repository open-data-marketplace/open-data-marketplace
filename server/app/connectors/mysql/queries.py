"""Bound-parameter INFORMATION_SCHEMA queries, ordered for keyset pagination."""

from sqlalchemy import bindparam, text

DATABASES = text("""
    SELECT SCHEMA_NAME AS schema_name,
           DEFAULT_CHARACTER_SET_NAME AS default_character_set_name,
           DEFAULT_COLLATION_NAME AS default_collation_name
    FROM INFORMATION_SCHEMA.SCHEMATA
    ORDER BY BINARY SCHEMA_NAME
""")

TABLES = text("""
    SELECT TABLE_NAME AS table_name, TABLE_TYPE AS table_type,
           ENGINE AS engine, TABLE_ROWS AS table_rows,
           TABLE_COLLATION AS table_collation, CREATE_OPTIONS AS create_options,
           DATA_LENGTH AS data_length, INDEX_LENGTH AS index_length,
           TABLE_COMMENT AS table_comment
    FROM INFORMATION_SCHEMA.TABLES
    WHERE BINARY TABLE_SCHEMA = BINARY :database
      AND BINARY TABLE_NAME > BINARY :after_table
      AND TABLE_TYPE IN :table_types
    ORDER BY BINARY TABLE_NAME
    LIMIT :page_size
""").bindparams(bindparam("table_types", expanding=True))

# Match the table scan's database comparison; classify types in the adapter.
RELATION_COUNTS = text("""
    SELECT TABLE_TYPE AS table_type, COUNT(*) AS total
    FROM INFORMATION_SCHEMA.TABLES
    WHERE BINARY TABLE_SCHEMA = BINARY :database
    GROUP BY TABLE_TYPE
""")

VIEWS_SQL = """
    SELECT TABLE_NAME AS table_name, IS_UPDATABLE AS is_updatable,
           SECURITY_TYPE AS security_type, CHECK_OPTION AS check_option
           {definition}
    FROM INFORMATION_SCHEMA.VIEWS
    WHERE BINARY TABLE_SCHEMA = BINARY :database AND BINARY TABLE_NAME IN :tables
    ORDER BY BINARY TABLE_NAME
"""
VIEWS = text(VIEWS_SQL.format(definition="")).bindparams(
    bindparam("tables", expanding=True)
)
VIEW_DEFINITIONS = text(
    VIEWS_SQL.format(definition=", VIEW_DEFINITION AS view_definition")
).bindparams(bindparam("tables", expanding=True))

COLUMNS = text("""
    SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name,
           DATA_TYPE AS data_type, COLUMN_TYPE AS column_type,
           IS_NULLABLE AS is_nullable, NUMERIC_PRECISION AS numeric_precision,
           NUMERIC_SCALE AS numeric_scale, ORDINAL_POSITION AS ordinal_position,
           CHARACTER_MAXIMUM_LENGTH AS character_maximum_length,
           CHARACTER_OCTET_LENGTH AS character_octet_length,
           DATETIME_PRECISION AS datetime_precision,
           CHARACTER_SET_NAME AS character_set_name, COLLATION_NAME AS collation_name,
           COLUMN_DEFAULT AS column_default, EXTRA AS extra,
           GENERATION_EXPRESSION AS generation_expression, COLUMN_KEY AS column_key,
           COLUMN_COMMENT AS column_comment
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE BINARY TABLE_SCHEMA = BINARY :database AND BINARY TABLE_NAME IN :tables
      AND (BINARY TABLE_NAME > BINARY :after_table
           OR (BINARY TABLE_NAME = BINARY :after_table AND ORDINAL_POSITION > :after_column))
    ORDER BY BINARY TABLE_NAME, ORDINAL_POSITION
    LIMIT :page_size
""").bindparams(bindparam("tables", expanding=True))

# Read dictionary views separately so a multi-table join cannot mix or omit composite key columns.
KEYS = text("""
    SELECT TABLE_SCHEMA AS table_schema, TABLE_NAME AS table_name,
           CONSTRAINT_NAME AS constraint_name,
           CASE WHEN REFERENCED_TABLE_NAME IS NOT NULL THEN 'FOREIGN KEY'
                ELSE 'PRIMARY KEY' END AS constraint_type,
           COLUMN_NAME AS column_name, ORDINAL_POSITION AS ordinal_position,
           REFERENCED_TABLE_SCHEMA AS referenced_table_schema,
           REFERENCED_TABLE_NAME AS referenced_table_name,
           REFERENCED_COLUMN_NAME AS referenced_column_name
    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
    WHERE BINARY TABLE_SCHEMA = BINARY :database AND BINARY TABLE_NAME IN :tables
      AND (CONSTRAINT_NAME = 'PRIMARY' OR REFERENCED_TABLE_NAME IS NOT NULL)
    ORDER BY BINARY TABLE_NAME, BINARY CONSTRAINT_NAME, ORDINAL_POSITION
""").bindparams(bindparam("tables", expanding=True))

FOREIGN_KEY_RULES = text("""
    SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS constraint_name,
           UPDATE_RULE AS update_rule, DELETE_RULE AS delete_rule
    FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS
    WHERE BINARY CONSTRAINT_SCHEMA = BINARY :database AND BINARY TABLE_NAME IN :tables
    ORDER BY BINARY TABLE_NAME, BINARY CONSTRAINT_NAME
""").bindparams(bindparam("tables", expanding=True))

INDEXES = text("""
    SELECT TABLE_NAME AS table_name, INDEX_NAME AS index_name,
           NON_UNIQUE AS non_unique, INDEX_TYPE AS index_type,
           INDEX_COMMENT AS index_comment, IS_VISIBLE AS is_visible,
           COLUMN_NAME AS column_name, EXPRESSION AS expression,
           SEQ_IN_INDEX AS seq_in_index, SUB_PART AS sub_part, COLLATION AS collation
    FROM INFORMATION_SCHEMA.STATISTICS
    WHERE BINARY TABLE_SCHEMA = BINARY :database AND BINARY TABLE_NAME IN :tables
    ORDER BY BINARY TABLE_NAME, BINARY INDEX_NAME, SEQ_IN_INDEX
""").bindparams(bindparam("tables", expanding=True))
