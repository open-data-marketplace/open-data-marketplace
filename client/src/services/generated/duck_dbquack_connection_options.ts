export interface DuckDBQuackConnectionOptions {
  tls?: boolean
  ssl_fingerprint?: string | null
  http_timeout?: number
  schemas?: string[] | null
  include_view_definitions?: boolean
}
