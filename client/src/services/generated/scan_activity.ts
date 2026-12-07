export interface ScanActivity {
  sequence: number
  at: string
  phase: "queued" | "preparing" | "reading" | "saving" | "lineage" | "reconciling" | "completed" | "failed" | "cancelled"
  level?: "info" | "warning" | "error"
  message: string
}
