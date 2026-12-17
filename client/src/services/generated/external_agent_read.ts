import type { ExternalAgentTokenRead } from './external_agent_token_read'

export interface ExternalAgentRead {
  id: number
  name: string
  description: string
  domain_id: number | null
  domain_role: "reader" | "steward" | "lead_data_steward"
  enabled: boolean
  permissions: string[]
  created_by_id: number | null
  created_at: string
  updated_at: string
  tokens?: ExternalAgentTokenRead[]
}
