export interface DomainRuleRead {
  name: string
  kind: "catalog" | "database" | "schema"
  match?: "exact" | "glob" | "regex"
  pattern: string
  parent_identity?: string | null
  enabled?: boolean
  logical_key?: string | null
  action: "domain" | "enterprise_shared" | "unassigned"
  domain_id?: number | null
  id: number
}
