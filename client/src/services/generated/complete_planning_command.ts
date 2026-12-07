import type { PlanningActionInput } from './planning_action_input'

export interface CompletePlanningCommand {
  expected_version: number
  remediation_approach: string
  data_domain_id: number
  owner_id: number
  responsible_team_name?: string | null
  priority: "low" | "medium" | "high" | "critical"
  target_at: string
  has_dependencies: boolean
  dependency_description?: string | null
  planning_notes?: string | null
  actions: PlanningActionInput[]
  removed_action_ids?: number[]
}
