"""MariaDB dictionary differences, with bounded parameters and no business-data queries."""

from sqlalchemy import bindparam, text

from app.connectors.mysql.queries import TABLES as MYSQL_TABLES

# Sequence-engine virtual tables and native SEQUENCE objects are never business table imports.
TABLES = text(
    MYSQL_TABLES.text.replace("TABLE_ROWS AS table_rows", "NULL AS table_rows")
    .replace(
        "DATA_LENGTH AS data_length, INDEX_LENGTH AS index_length",
        "NULL AS data_length, NULL AS index_length",
    )
    .replace(
        "AND TABLE_TYPE IN :table_types",
        "AND COALESCE(ENGINE, '') <> 'SEQUENCE' AND TABLE_TYPE IN :table_types",
    )
).bindparams(bindparam("table_types", expanding=True))

# MariaDB exposes IGNORED instead of MySQL's IS_VISIBLE, and has no STATISTICS.EXPRESSION field.
INDEXES = text("""
SELECT TABLE_NAME AS table_name,INDEX_NAME AS index_name,NON_UNIQUE AS non_unique,
 INDEX_TYPE AS index_type,INDEX_COMMENT AS index_comment,
 CASE WHEN IGNORED='YES' THEN 'NO' ELSE 'YES' END AS is_visible,
 COLUMN_NAME AS column_name,NULL AS expression,SEQ_IN_INDEX AS seq_in_index,SUB_PART AS sub_part,COLLATION AS collation
FROM information_schema.STATISTICS
WHERE BINARY TABLE_SCHEMA=BINARY :database AND BINARY TABLE_NAME IN :tables
ORDER BY BINARY TABLE_NAME,BINARY INDEX_NAME,SEQ_IN_INDEX
""").bindparams(bindparam("tables", expanding=True))

UNIQUE = text("""
SELECT tc.TABLE_NAME AS table_name,tc.CONSTRAINT_NAME AS name,k.COLUMN_NAME AS column_name,k.ORDINAL_POSITION AS position
FROM information_schema.TABLE_CONSTRAINTS tc
JOIN information_schema.KEY_COLUMN_USAGE k ON BINARY k.CONSTRAINT_SCHEMA=BINARY tc.CONSTRAINT_SCHEMA AND BINARY k.TABLE_NAME=BINARY tc.TABLE_NAME AND BINARY k.CONSTRAINT_NAME=BINARY tc.CONSTRAINT_NAME
WHERE BINARY tc.CONSTRAINT_SCHEMA=BINARY :database AND BINARY tc.TABLE_NAME IN :tables AND tc.CONSTRAINT_TYPE='UNIQUE'
ORDER BY BINARY tc.TABLE_NAME,BINARY tc.CONSTRAINT_NAME,k.ORDINAL_POSITION
""").bindparams(bindparam("tables", expanding=True))

CHECKS = text("""
SELECT TABLE_NAME AS table_name,CONSTRAINT_NAME AS name,CHECK_CLAUSE AS expression,LEVEL AS level
FROM information_schema.CHECK_CONSTRAINTS
WHERE BINARY CONSTRAINT_SCHEMA=BINARY :database AND BINARY TABLE_NAME IN :tables
ORDER BY BINARY TABLE_NAME,BINARY CONSTRAINT_NAME
""").bindparams(bindparam("tables", expanding=True))
