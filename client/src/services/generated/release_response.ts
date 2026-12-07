import type { JsonValue } from './json_value'
import type { CompatibilityReport } from './compatibility_report'

export interface ReleaseResponse {
  id: number
  data_product_id: number
  version: string
  declaration: Record<string, JsonValue>
  schema_snapshot: Record<string, JsonValue>
  schema_sha256: string
  profile_version: string
  channel: "api" | "mcp" | "native_assistant" | "steward_ui"
  actor_user_id: number | null
  actor_agent_id: number | null
  actor_application_id?: number | null
  created_at: string
  updated_at: string
  original_submitted_yaml: string | null
  declaration_yaml?: string | null
  declaration_source: string
  declaration_sha256: string
  schema_snapshot_sha256: string
  standard_version: string
  policy_version: string
  predecessor_release_id: number | null
  resolved_references: Record<string, JsonValue>
  validation_report: Record<string, JsonValue>
  family_id: number
  environment: string
  actor_snapshot: Record<string, JsonValue>
  source_repository: string | null
  source_commit: string | null
  source_pipeline: string | null
  source_run: string | null
  publisher_name?: string | null
  change_summary?: string[]
  compatibility_status?: string
  comparison?: CompatibilityReport | null
}
