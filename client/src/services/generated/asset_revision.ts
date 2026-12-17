import type { AssetFieldChange } from './asset_field_change'

export interface AssetRevision {
  revision: number
  recorded_at: string
  source: "scan" | "user" | "system" | "api" | "publication"
  actor: string
  run_id: number | null
  operation_id: number | null
  changes: AssetFieldChange[]
}
