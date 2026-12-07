export interface AgentInvocationRead {
  id: number
  agent_id: number | null
  credential_id: number | null
  agent_name: string
  domain_id: number | null
  tool_name: string
  action: string | null
  correlation_id: string
  outcome: "succeeded" | "denied" | "failed"
  status_code: number
  duration_ms: number
  created_at: string
}
