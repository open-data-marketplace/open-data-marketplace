import type { SemanticServiceStatus } from './semantic_service_status'
import type { SemanticIndexStatistics } from './semantic_index_statistics'

export interface SemanticServicesStatus {
  checked_at: string
  embedding: SemanticServiceStatus
  indexing: SemanticServiceStatus
  embedding_backend: 'qwen3_local' | 'azure_openai'
  embedding_loaded_in_api: boolean
  statistics: SemanticIndexStatistics
  active_model: string | null
  model_revision: string | null
  active_workers: number
  last_heartbeat_at: string | null
  vector_store_ready: boolean
}
