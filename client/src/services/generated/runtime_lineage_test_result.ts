export interface RuntimeLineageTestResult {
  success: boolean
  code: "success" | "empty" | "authentication_failed" | "permission_denied" | "warehouse_error" | "query_failed" | "incomplete_results" | "timeout" | "cancelled"
  message: string
  action: string
  rows?: number
}
