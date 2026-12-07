export interface McpLogEntry {
  id: number
  timestamp: string
  caller_kind: 'user' | 'agent'
  agent_id: number | null
  agent_name: string | null
  username: string | null
  email: string | null
  domain_id: number | null
  tool_name: string
  action: string | null
  correlation_id: string
  outcome: 'succeeded' | 'denied' | 'failed'
  status_code: number
  duration_ms: number
}
