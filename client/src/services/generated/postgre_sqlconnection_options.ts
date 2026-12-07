export interface PostgreSQLConnectionOptions {
  connect_timeout?: number
  statement_timeout?: number
  schemas?: string[] | null
  include_view_definitions?: boolean
}
