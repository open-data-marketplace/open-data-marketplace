import type { SemanticConfiguredModel } from './semantic_configured_model'

export interface SemanticSetupStatus {
  state: "NOT_CONFIGURED" | "MODEL_AVAILABLE" | "PREPARED" | "STARTING" | "READY"
  available_models: SemanticConfiguredModel[]
  active_model_id: number | null
  active_model_name: string | null
  requires_model_switch: boolean
  vector_store_ready: boolean
  worker_ready: boolean
  detail: string
}
