export interface LogicalImportRequest {
  name: string
  description?: string
  data_domain_id?: number | null
  application_domain_id?: number | null
  model_id?: number | null
  mode?: "create" | "merge" | "synchronize" | "replace"
  filename: string
  content: string
  preview_token?: string | null
  confirm_removals?: boolean
}
