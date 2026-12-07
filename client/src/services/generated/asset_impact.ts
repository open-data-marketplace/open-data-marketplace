export interface AssetImpact {
  id: number
  name: string
  qualified_name: string | null
  current_domain_kind: string
  current_domain_id: number | null
  new_domain_kind: string
  new_domain_id: number | null
  reason: string
  container_name?: string | null
  proposed_domain_kind?: string | null
  proposed_domain_id?: number | null
  ownership_exception?: string | null
  data_owner_id?: number | null
  data_owner_name?: string | null
}
