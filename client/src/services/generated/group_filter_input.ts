export interface GroupFilterInput {
  name: string
  match?: "exact" | "glob" | "regex"
  pattern: string
  parent_identity?: string | null
  enabled?: boolean
  logical_key?: string | null
  kind: "catalog" | "database" | "schema" | "table"
  action?: "exclude"
  id?: string | null
  suspend_inherited_domain?: boolean
}
