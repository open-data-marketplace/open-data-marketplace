import type { UnityCatalogConnectionOptions } from './unity_catalog_connection_options'
import type { DuckDBQuackConnectionOptions } from './duck_dbquack_connection_options'
import type { OracleConnectionOptions } from './oracle_connection_options'
import type { SQLServerConnectionOptions } from './sqlserver_connection_options'
import type { ODBCConnectionOptions } from './odbcconnection_options'
import type { PostgreSQLConnectionOptions } from './postgre_sqlconnection_options'
import type { MongoDBConnectionOptions } from './mongo_dbconnection_options'
import type { MySQLConnectionOptions } from './my_sqlconnection_options'
import type { SodaConnectionOptions } from './soda_connection_options'

export interface SourceSystemConnectionUpdate {
  connector_type?: string | null
  host?: string | null
  port?: number | null
  database_name?: string | null
  username?: string | null
  connection_options_json?: UnityCatalogConnectionOptions | DuckDBQuackConnectionOptions | OracleConnectionOptions | SQLServerConnectionOptions | ODBCConnectionOptions | PostgreSQLConnectionOptions | MongoDBConnectionOptions | MySQLConnectionOptions | SodaConnectionOptions | null
  ssl_mode?: string | null
  is_enabled?: boolean | null
}
