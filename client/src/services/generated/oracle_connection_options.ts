export interface OracleConnectionOptions {
  connect_timeout?: number
  call_timeout?: number
  schemas?: string[] | null
  include_view_definitions?: boolean
  tls?: boolean
}
