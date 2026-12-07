export interface ExternalAgentTokenCreate {
  name: string
  description: string
  domain_id: number
  domain_role?: "reader" | "steward" | "lead_data_steward"
  enabled?: boolean
  permissions?: string[]
  expires_at?: string | null
}
