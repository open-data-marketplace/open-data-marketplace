export interface LineageIssue {
  severity: "error" | "warning"
  code: string
  path: string
  message: string
}
