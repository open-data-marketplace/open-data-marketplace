export interface UseCaseActivityCreate {
  name: string
  description: string
  activity_type?: "manual" | "automated" | "ai_agentic" | "hybrid" | null
  owner_override_id?: number | null
}
