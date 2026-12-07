import type { FilterPreview } from './filter_preview'

export interface ValidationResult {
  valid: boolean
  official_status: "valid" | "not_run"
  marketplace_status: "valid"
  schema_reference?: string | null
  schema_sha256?: string | null
  previews?: FilterPreview[]
}
