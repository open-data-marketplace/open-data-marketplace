export interface CatalogRuleInput {
  name: string
  action: "include" | "exclude"
  match?: "exact" | "glob" | "regex"
  expression?: string
  container_ids?: number[]
  names?: string[]
  domain_kind?: "domain" | "enterprise_shared" | "unassigned" | null
  domain_id?: number | null
}
