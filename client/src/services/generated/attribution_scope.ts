export interface AttributionScope {
  kind: "summary" | "domain" | "enterprise_shared" | "unassigned"
  domain_id?: number | null
  domain_name?: string | null
  resolved_domain_ids: number[]
  include_enterprise_shared: boolean
  include_unassigned: boolean
  domain_scope: "direct" | "descendants"
}
