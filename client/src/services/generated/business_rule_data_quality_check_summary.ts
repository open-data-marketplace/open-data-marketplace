export interface BusinessRuleDataQualityCheckSummary {
  id: number
  name: string
  check_type: string | null
  severity: "low" | "medium" | "high" | "critical"
  status: "active" | "inactive" | "deprecated"
  asset_id: number
  asset_name?: string | null
  source_system_name?: string | null
}
