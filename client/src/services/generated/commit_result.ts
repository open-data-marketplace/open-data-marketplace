export interface CommitResult {
  import_id: string
  audit_reference: string
  created: number
  updated: number
  unchanged: number
  created_ids: number[]
  updated_ids: number[]
  unchanged_ids: number[]
}
