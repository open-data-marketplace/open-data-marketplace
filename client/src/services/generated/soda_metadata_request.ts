import type { SourceSystemConnectionCreate } from './source_system_connection_create'

export interface SodaMetadataRequest {
  connection: SourceSystemConnectionCreate
  source_system_id?: number | null
}
