export interface LineageImportRequest {
  content: string
  mappings?: Record<string, number>
  create_assets?: string[]
  origin?: "manual" | "json_import"
  filename?: string | null
}
