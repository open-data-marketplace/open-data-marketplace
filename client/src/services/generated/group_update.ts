export interface GroupUpdate {
  name?: string | null
  description?: string
  source_rule_key?: string | null
  domain_id?: number | null
  active?: boolean
  revision: number
}
