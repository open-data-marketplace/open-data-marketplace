export interface MySQLConnectionOptions {
  connect_timeout?: number | null
  read_timeout?: number | null
  write_timeout?: number | null
  charset?: "utf8mb4" | "utf8" | "ascii" | "latin1" | null
  ssl_ca?: string | null
  verify_server_certificate?: boolean
  include_system_databases?: boolean
  include_view_definitions?: boolean
}
