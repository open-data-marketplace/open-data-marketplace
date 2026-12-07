export interface CatalogRuleRead {
  key: string
  name: string
  action: "include" | "exclude"
  match: "exact" | "glob" | "regex"
  expression: string
  names: string[]
  domain_kind?: "domain" | "enterprise_shared" | "unassigned" | null
  domain_id?: number | null
  matching_catalogs: number
}
