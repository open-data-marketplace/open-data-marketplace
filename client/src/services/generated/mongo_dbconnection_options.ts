export interface MongoDBConnectionOptions {
  auth_source?: string | null
  replica_set?: string | null
  srv?: boolean
  tls?: boolean
  tls_ca_file?: string | null
  server_selection_timeout_ms?: number
  connect_timeout_ms?: number
  socket_timeout_ms?: number
  query_timeout_ms?: number
  scan_timeout_seconds?: number
  collections?: string[] | null
  sampling?: boolean
  sample_documents?: number
  max_depth?: number
  array_elements?: number
  max_fields?: number
  max_sample_bytes?: number
}
