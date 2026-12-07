"""Database-local system catalog queries; all selection values use bound parameters."""

DATABASE = "SELECT DB_NAME() AS name, DB_ID() AS oid"
SCHEMAS = """SELECT s.schema_id AS oid,s.name,
 CAST(ep.value AS nvarchar(max)) AS description,
 HAS_PERMS_BY_NAME(s.name,'SCHEMA','VIEW DEFINITION') AS can_view,
 HAS_PERMS_BY_NAME(s.name,'SCHEMA','SELECT') AS can_select
 FROM sys.schemas s LEFT JOIN sys.extended_properties ep
 ON ep.class=3 AND ep.major_id=s.schema_id AND ep.minor_id=0 AND ep.name=N'MS_Description'
 WHERE s.name NOT IN ('sys','INFORMATION_SCHEMA','guest','db_owner','db_accessadmin','db_securityadmin','db_ddladmin','db_backupoperator','db_datareader','db_datawriter','db_denydatareader','db_denydatawriter') ORDER BY s.schema_id"""
RELATIONS = """SELECT o.object_id AS oid,o.name,RTRIM(o.type) AS kind,o.create_date,
 CAST(ep.value AS nvarchar(max)) AS description,
 HAS_PERMS_BY_NAME(QUOTENAME(s.name)+N'.'+QUOTENAME(o.name),'OBJECT','SELECT') AS accessible
 FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
 LEFT JOIN sys.extended_properties ep ON ep.class=1 AND ep.major_id=o.object_id AND ep.minor_id=0 AND ep.name=N'MS_Description'
 WHERE o.schema_id=:schema_id AND o.type IN ('U','V') AND o.is_ms_shipped=0 ORDER BY o.object_id"""
# Match the discovery query's user-object and schema filters.
RELATION_COUNTS = """SELECT RTRIM(o.type) AS kind, COUNT_BIG(*) AS total FROM sys.objects o
 WHERE o.schema_id IN :schema_ids AND o.type IN ('U','V') AND o.is_ms_shipped=0 GROUP BY o.type"""
COLUMNS = """SELECT c.column_id AS position,c.name,t.name AS data_type,ts.name AS type_schema,
 t.is_user_defined,c.max_length,c.precision,c.scale,c.is_nullable AS nullable,
 c.is_identity,c.is_computed,CAST(ic.seed_value AS nvarchar(100)) AS identity_seed,
 CAST(ic.increment_value AS nvarchar(100)) AS identity_increment,
 dc.definition AS default_expression,cc.definition AS computed_expression,
 CAST(ep.value AS nvarchar(max)) AS description
 FROM sys.columns c JOIN sys.types t ON t.user_type_id=c.user_type_id
 JOIN sys.schemas ts ON ts.schema_id=t.schema_id
 LEFT JOIN sys.default_constraints dc ON dc.object_id=c.default_object_id
 LEFT JOIN sys.identity_columns ic ON ic.object_id=c.object_id AND ic.column_id=c.column_id
 LEFT JOIN sys.computed_columns cc ON cc.object_id=c.object_id AND cc.column_id=c.column_id
 LEFT JOIN sys.extended_properties ep ON ep.class=1 AND ep.major_id=c.object_id AND ep.minor_id=c.column_id AND ep.name=N'MS_Description'
 WHERE c.object_id=:object_id ORDER BY c.column_id"""
INDEXES = """SELECT i.index_id,i.name,i.type_desc,i.is_unique,i.is_primary_key,i.is_unique_constraint,
 i.has_filter,i.filter_definition,ic.key_ordinal,ic.index_column_id,ic.is_descending_key,
 ic.is_included_column,c.name AS column_name
 FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
 JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
 WHERE i.object_id=:object_id AND i.index_id>0 AND i.is_hypothetical=0
 ORDER BY i.index_id,ic.index_column_id"""
FOREIGN_KEYS = """SELECT f.object_id AS oid,f.name,f.delete_referential_action_desc AS delete_action,
 f.update_referential_action_desc AS update_action,f.is_disabled,f.is_not_trusted,
 fk.constraint_column_id AS ordinal_position,sc.name AS source_column,
 ts.name AS target_schema,t.name AS target_table,tc.name AS target_column
 FROM sys.foreign_keys f JOIN sys.foreign_key_columns fk ON fk.constraint_object_id=f.object_id
 JOIN sys.columns sc ON sc.object_id=fk.parent_object_id AND sc.column_id=fk.parent_column_id
 JOIN sys.objects t ON t.object_id=fk.referenced_object_id
 JOIN sys.schemas ts ON ts.schema_id=t.schema_id
 JOIN sys.columns tc ON tc.object_id=fk.referenced_object_id AND tc.column_id=fk.referenced_column_id
 WHERE f.parent_object_id=:object_id ORDER BY f.object_id,fk.constraint_column_id"""
DEFINITION = "SELECT definition FROM sys.sql_modules WHERE object_id=:object_id"
