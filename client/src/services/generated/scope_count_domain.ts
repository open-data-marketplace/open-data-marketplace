export interface ScopeCountDomain {
  domain_kind: "domain" | "enterprise_shared" | "unassigned"
  domain_id: number | null
  catalogs?: number
  schemas?: number
  tables?: number
  views?: number
}
