export interface ExternalApplicationTokenCreated {
  id: number
  token_prefix: string
  created_by_id: number
  expires_at: string | null
  revoked_at: string | null
  created_at: string
  updated_at: string
  token: string
}
