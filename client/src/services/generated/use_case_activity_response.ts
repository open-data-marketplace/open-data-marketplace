import type { UseCaseActivityOwner } from './use_case_activity_owner'

export interface UseCaseActivityResponse {
  id: number
  name: string
  description: string
  activity_type: "manual" | "automated" | "ai_agentic" | "hybrid" | null
  owner: UseCaseActivityOwner
  inherits_owner: boolean
}
