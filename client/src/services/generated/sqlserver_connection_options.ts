export interface SQLServerConnectionOptions {
  encrypt?: boolean
  trust_server_certificate?: boolean
  connect_timeout?: number
  query_timeout?: number
  schemas?: string[] | null
  include_view_definitions?: boolean
}
