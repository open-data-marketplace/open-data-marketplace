export interface ImportIssue {
  code: string
  field?: string | null
  message: string
  severity?: "error" | "warning"
}
