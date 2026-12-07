import type { ContainerInput } from './container_input'
import type { Decision } from './decision'

export interface FilterGroupDecision {
  container_id?: number
  children_count?: number
  state?: "included" | "excluded" | "pending" | "conflicting"
  container: ContainerInput
  decision: Decision
  editable: boolean
  access: "editable" | "read_only" | "platform_locked"
  assignment_source: "group_rule" | "inherited_rule" | "group_default"
  reason: string
}
