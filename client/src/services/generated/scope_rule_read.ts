export interface ScopeRuleRead {
  name: string
  kind: "catalog" | "database" | "schema"
  match?: "exact" | "glob" | "regex"
  pattern: string
  parent_identity?: string | null
  enabled?: boolean
  logical_key?: string | null
  action: "include" | "exclude"
  id: number
}
