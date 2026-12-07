export interface ExternalAgentTokenCreated {
  id: number
  name: string
  description: string
  agent_id: number | null
  domain_id: number | null
  domain_role: "reader" | "steward" | "lead_data_steward"
  enabled: boolean
  permissions: string[]
  token_prefix: string
  created_by_id: number
  expires_at: string | null
  revoked_at: string | null
  created_at: string
  updated_at: string
  token: string
}
