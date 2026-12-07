export interface UnityReconciliationFinding {
  asset_id: number
  kind: string
  path: string[]
  status: "access_denied" | "not_seen" | "confirmed_missing"
  last_seen_at: string | null
  scan_ids: number[]
}
